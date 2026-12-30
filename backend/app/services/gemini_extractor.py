"""Tier-2 multimodal extractor using the official google-genai SDK (>= 3.8.0) and gemini-3.5-flash-lite.

Uses client.interactions.create(...) with strict structured JSON output matching GeminiExtractionResult.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, Protocol

from app.models.schemas import (
    AccountRecord,
    CategoryRecord,
    ExtractedExpenseItem,
    GeminiExtractionResult,
    PaymentMode,
)
from app.services.tier1_parser import bind_cash_account

# Approximate Gemini 3.5 Flash-Lite rates for telemetry (USD per 1M tokens).
_INPUT_COST_PER_M = 0.10
_OUTPUT_COST_PER_M = 0.40


@dataclass
class ExtractionOutcome:
    result: GeminiExtractionResult
    tokens_in: int = 0
    tokens_out: int = 0
    est_cost_usd: float = 0.0


class GeminiExtractorProtocol(Protocol):
    def extract(
        self,
        raw_text: str,
        mime_type: str | None,
        file_bytes: bytes | None,
        logged_by: str,
        accounts: list[AccountRecord],
        categories: list[CategoryRecord],
    ) -> ExtractionOutcome: ...


def build_system_prompt(accounts: list[AccountRecord], categories: list[CategoryRecord]) -> str:
    acc_lines = ", ".join(
        f"{a.account_id} ({a.display_name}, mode={a.payment_mode}, owner={a.owner}, last4={a.last4})"
        for a in accounts
    )
    cat_lines = ", ".join(c.category_name for c in categories)
    return (
        "You are an Indian family business expense extractor.\n"
        "Rules:\n"
        "1. Return strictly JSON matching the schema with an 'expenses' array.\n"
        "2. All expenses are business expenses for Indian year-end taxation. "
        "Travel bookings, flights, trains, buses, cabs, tolls, and Paytm Travel belong in "
        "'Transport / Cab / Toll / Metro'; hotels and overnight stays belong in 'Lodging'.\n"
        "3. ABSTENTION RULE: If a receipt is a pre-payment thermal bill (no PAID/UPI/Card/Cash proof), "
        "set payment_mode=null and account_id=null. NEVER guess the tender.\n"
        "4. MULTI-RECEIPT & MULTI-TICKET RULE: A single photo or PDF may contain MULTIPLE separate "
        "physical receipts, bills, invoices, or tickets (from the same merchant OR different merchants, "
        "placed side-by-side or stacked, e.g. two Metro tickets with different ticket numbers under one "
        "order ID). Emit ONE separate item in 'expenses' for EACH distinct physical receipt/ticket. "
        "NEVER sum multiple receipts into one entry. Preserve each slip's distinct ticket_or_ref_nos, "
        "order_or_bill_id, merchant_canonical, amount_net, and payment_mode.\n"
        "5. MULTI-PAGE PDF RULE: Read ALL pages. Extract route/trip notes from Page 2+. "
        "IGNORE loyalty credits/cashback earned (e.g. Uber One credits earned) — only extract the payable fare.\n"
        "6. PAYER RULE: If a receipt prints a passenger/customer name matching p1/Pratyush, p2/Utkarsh, "
        "or p3/Dipashri, set payer to that member ID (distinct from logged_by).\n"
        "7. OPTIONAL CHARGE RULE: Put discretionary service charges separately in optional_charge_amount; "
        "keep food/base total in amount_subtotal, GST in tax_amount, and printed Grand Total in amount_gross/amount_net.\n"
        "8. SMS/FASTag RULE: Ignore clipped prior amounts and available balance figures.\n"
        "9. NON-EXPENSE RULE: If the input is only a UPI mandate creation/modification/revocation, "
        "collect or approval request, pre-debit reminder, statement/due-date notice, declined/failed payment, "
        "or incoming non-refund credit (no money actually spent), return an empty expenses array: {\"expenses\": []}.\n"
        f"Available Accounts: {acc_lines}\n"
        f"Available Categories: {cat_lines}\n"
    )


def post_validate_items(
    items: list[ExtractedExpenseItem],
    logged_by: str,
    accounts: list[AccountRecord],
) -> list[ExtractedExpenseItem]:
    """Enforce deterministic business invariants on LLM output."""
    valid_account_ids = {a.account_id for a in accounts}
    validated: list[ExtractedExpenseItem] = []
    for item in items:
        if item.account_id and item.account_id not in valid_account_ids:
            item.account_id = None
        if item.amount_net <= 0 and item.amount_gross > 0:
            item.amount_net = item.amount_gross
        if item.amount_gross <= 0 and item.amount_net > 0:
            item.amount_gross = item.amount_net
        if item.amount_subtotal <= 0 and item.amount_net > 0:
            item.amount_subtotal = round(
                max(0.0, item.amount_net - item.tax_amount - item.optional_charge_amount),
                2,
            )
        if not item.payer:
            item.payer = logged_by
        if item.payment_mode == PaymentMode.CASH and not item.account_id:
            item.account_id = bind_cash_account(item.payer, accounts)
        if not item.merchant_canonical:
            item.merchant_canonical = item.merchant_raw or "Unknown Merchant"
        validated.append(item)
    return validated


class GeminiInteractionsExtractor:
    """Production extractor backed by google-genai Client.interactions.create."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        self.api_key = api_key
        self.model = model
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def extract(
        self,
        raw_text: str,
        mime_type: str | None,
        file_bytes: bytes | None,
        logged_by: str,
        accounts: list[AccountRecord],
        categories: list[CategoryRecord],
    ) -> ExtractionOutcome:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured for Tier-2 extraction.")

        client = self._get_client()
        contents: list[dict[str, Any]] = []
        if raw_text:
            contents.append({"type": "text", "text": f"logged_by={logged_by}\n{raw_text}"})
        else:
            contents.append(
                {
                    "type": "text",
                    "text": (
                        f"logged_by={logged_by}\n"
                        "Extract EVERY distinct receipt, bill, or ticket visible in this image "
                        "or document as its own item in 'expenses'."
                    ),
                }
            )

        if file_bytes and mime_type:
            b64 = base64.b64encode(file_bytes).decode("ascii")
            block_type = "document" if mime_type == "application/pdf" else "image"
            contents.append({"type": block_type, "mime_type": mime_type, "data": b64})

        interaction = client.interactions.create(
            model=self.model,
            system_instruction=build_system_prompt(accounts, categories),
            input=contents,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": GeminiExtractionResult.model_json_schema(),
            },
        )

        output_text = interaction.output_text or '{"expenses": []}'
        parsed = GeminiExtractionResult.model_validate(json.loads(output_text))
        parsed.expenses = post_validate_items(parsed.expenses, logged_by, accounts)

        usage = getattr(interaction, "usage", None)
        tokens_in = int(
            getattr(usage, "total_input_tokens", None)
            or getattr(usage, "input_tokens", 0)
            or 0
        )
        tokens_out = int(
            getattr(usage, "total_output_tokens", None)
            or getattr(usage, "output_tokens", 0)
            or 0
        )
        cost = round(
            (tokens_in / 1_000_000) * _INPUT_COST_PER_M
            + (tokens_out / 1_000_000) * _OUTPUT_COST_PER_M,
            6,
        )
        return ExtractionOutcome(
            result=parsed,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            est_cost_usd=cost,
        )
