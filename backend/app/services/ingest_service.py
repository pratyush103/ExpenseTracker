"""Synchronous hot-path ingestion orchestrator shared by FastAPI /api/ingest and Cloud Run Jobs."""

from __future__ import annotations

import base64
import uuid

from app.logging_utils import format_ist, get_logger, indian_fy, log_event, month_key
from app.models.schemas import (
    AuditLogEntry,
    ExtractedExpenseItem,
    IngestRequest,
    IngestResponse,
    PaymentMode,
    RawEventRecord,
    RawEventStatus,
    SourceChannel,
    StagedTransaction,
    StoredExtractedItem,
    TxStatus,
    TxType,
)
from app.repositories import BaseExpenseRepository
from app.repositories.drive_repo import BaseDriveRepository
from app.services.gemini_extractor import GeminiExtractorProtocol
from app.services.reconciliation import compute_payload_sha256
from app.services.tier1_parser import bind_cash_account, parse_tier1_sms, rank_accounts

logger = get_logger("app.ingest")


def _parse_dt_for_fy(ts: str):
    from datetime import datetime

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(ts[: len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


class IngestService:
    def __init__(
        self,
        repo: BaseExpenseRepository,
        drive: BaseDriveRepository,
        gemini: GeminiExtractorProtocol | None = None,
    ) -> None:
        self.repo = repo
        self.drive = drive
        self.gemini = gemini

    def ingest(self, request: IngestRequest, logged_by: str) -> IngestResponse:
        now_str = request.timestamp_ist or format_ist()
        file_bytes = base64.b64decode(request.file_base64) if request.file_base64 else None
        payload_hash = compute_payload_sha256(
            file_bytes=file_bytes,
            message_id=request.message_id,
            sender=request.sender_or_origin,
            raw_text=request.raw_text,
            timestamp_ist=now_str,
        )

        # Tier-1 exact duplicate short-circuit.
        existing = self.repo.find_raw_event_by_hash(payload_hash)
        if existing is not None:
            raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
            dup_event = RawEventRecord(
                raw_event_id=raw_event_id,
                received_at_ist=now_str,
                source_channel=request.source_channel,
                logged_by=logged_by,
                payload_sha256=payload_hash,
                sender_or_origin=request.sender_or_origin,
                raw_text=request.raw_text,
                parse_tier="TIER1_EXACT_DUP",
                status=RawEventStatus.SKIPPED_EXACT_DUP,
                error_message=f"Duplicate of {existing.raw_event_id}",
            )
            self.repo.append_raw_event(dup_event)
            self.repo.append_audit_log(
                AuditLogEntry(
                    log_id=f"aud-{uuid.uuid4().hex[:10]}",
                    timestamp_ist=now_str,
                    component="expense-api",
                    action="INGEST_SKIPPED_DUP",
                    raw_event_id=raw_event_id,
                    dedup_outcome="SKIPPED_EXACT_DUP",
                    details=f"Matches {existing.raw_event_id}",
                )
            )
            log_event(
                logger,
                "ingest_exact_dup",
                raw_event_id=raw_event_id,
                dedup_outcome="SKIPPED_EXACT_DUP",
            )
            return IngestResponse(
                raw_event_id=raw_event_id,
                tx_ids=[],
                status=RawEventStatus.SKIPPED_EXACT_DUP.value,
                clarification_needed=False,
                dedup_outcome="SKIPPED_EXACT_DUP",
            )

        # Archive media to Drive when present.
        drive_file_id = ""
        drive_file_url = ""
        if file_bytes:
            file_name = request.file_name or f"receipt-{uuid.uuid4().hex[:8]}"
            mime_type = request.mime_type or "application/octet-stream"
            drive_file_id, drive_file_url = self.drive.upload_receipt(
                file_bytes=file_bytes,
                file_name=file_name,
                mime_type=mime_type,
            )

        raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
        raw_event = RawEventRecord(
            raw_event_id=raw_event_id,
            received_at_ist=now_str,
            source_channel=request.source_channel,
            logged_by=logged_by,
            payload_sha256=payload_hash,
            sender_or_origin=request.sender_or_origin,
            raw_text=request.raw_text,
            drive_file_id=drive_file_id,
            drive_file_url=drive_file_url,
            status=RawEventStatus.RECEIVED,
        )
        self.repo.append_raw_event(raw_event)

        accounts = self.repo.get_accounts()
        categories = self.repo.get_categories()

        extracted_items: list[ExtractedExpenseItem] = []
        tokens_in = 0
        tokens_out = 0
        est_cost = 0.0
        parse_tier = "TIER1"

        try:
            if request.source_channel == SourceChannel.QUICK_CASH and request.amount_hint:
                payer = request.payer_hint or logged_by
                extracted_items = [
                    ExtractedExpenseItem(
                        tx_datetime_ist=now_str,
                        merchant_raw=request.note_override or "Cash Expense",
                        merchant_canonical=request.note_override or "Cash Expense",
                        category=request.category_hint or "Misc / Uncategorized",
                        amount_subtotal=round(request.amount_hint, 2),
                        amount_gross=round(request.amount_hint, 2),
                        amount_net=round(request.amount_hint, 2),
                        payment_mode=PaymentMode.CASH,
                        account_id=request.account_hint or bind_cash_account(payer, accounts),
                        payer=payer,
                        notes=request.note_override or "Quick Cash FAB",
                        confidence=1.0,
                    )
                ]
                parse_tier = "QUICK_CASH"
            elif (
                request.source_channel
                in {
                    SourceChannel.SMS,
                    SourceChannel.NOTIFICATION,
                    SourceChannel.GMAIL,
                }
                and not file_bytes
            ):
                t1 = parse_tier1_sms(
                    raw_text=request.raw_text,
                    sender=request.sender_or_origin,
                    logged_by=logged_by,
                    accounts=accounts,
                    categories=categories,
                    fallback_timestamp_ist=now_str,
                )
                if t1 is not None:
                    extracted_items = [t1]
                    parse_tier = "TIER1_DETERMINISTIC"
                elif self.gemini is not None:
                    parse_tier = "TIER2_GEMINI"
                    outcome = self.gemini.extract(
                        raw_text=request.raw_text,
                        mime_type=None,
                        file_bytes=None,
                        logged_by=logged_by,
                        accounts=accounts,
                        categories=categories,
                    )
                    extracted_items = outcome.result.expenses
                    tokens_in, tokens_out, est_cost = (
                        outcome.tokens_in,
                        outcome.tokens_out,
                        outcome.est_cost_usd,
                    )
            else:
                if self.gemini is None:
                    raise RuntimeError("Gemini extractor unavailable for multimodal payload.")
                parse_tier = "TIER2_GEMINI"
                outcome = self.gemini.extract(
                    raw_text=request.raw_text or (request.note_override or ""),
                    mime_type=request.mime_type,
                    file_bytes=file_bytes,
                    logged_by=logged_by,
                    accounts=accounts,
                    categories=categories,
                )
                extracted_items = outcome.result.expenses
                tokens_in, tokens_out, est_cost = (
                    outcome.tokens_in,
                    outcome.tokens_out,
                    outcome.est_cost_usd,
                )
        except Exception as exc:
            raw_event.status = RawEventStatus.FAILED
            raw_event.parse_tier = parse_tier
            raw_event.error_message = str(exc)[:300]
            self.repo.update_raw_event(raw_event)
            self.repo.append_audit_log(
                AuditLogEntry(
                    log_id=f"aud-{uuid.uuid4().hex[:10]}",
                    timestamp_ist=now_str,
                    component="expense-api",
                    action="INGEST_FAILED",
                    raw_event_id=raw_event_id,
                    status="ERROR",
                    details=str(exc)[:300],
                )
            )
            raise

        # Persist 02_Extracted_Items and 03_Staging_Reconciled.
        stored_items: list[StoredExtractedItem] = []
        tx_ids: list[str] = []
        clarification_needed = False
        clarification_reason = ""

        for item in extracted_items:
            if request.account_hint and not item.account_id:
                item.account_id = request.account_hint
            if request.payer_hint:
                item.payer = request.payer_hint
            if request.note_override and request.note_override not in item.notes:
                item.notes = f"{item.notes} | {request.note_override}".strip(" |")

            item_id = f"itm-{uuid.uuid4().hex[:10]}"
            stored_items.append(
                StoredExtractedItem(
                    item_id=item_id,
                    raw_event_id=raw_event_id,
                    **item.model_dump(),
                )
            )

            tx_id = f"tx-{uuid.uuid4().hex[:10]}"
            tx_dt_obj = _parse_dt_for_fy(item.tx_datetime_ist)
            fy_label = indian_fy(tx_dt_obj) if tx_dt_obj else indian_fy(_parse_dt_for_fy(now_str))
            m_key = month_key(tx_dt_obj) if tx_dt_obj else month_key(_parse_dt_for_fy(now_str))

            missing_tender = item.payment_mode is None or item.account_id is None
            if missing_tender:
                status = TxStatus.PENDING_CLARIFICATION
                reason = "MISSING_PAYMENT_ACCOUNT"
                clarification_needed = True
                clarification_reason = reason
            else:
                status = TxStatus.CONFIRMED
                reason = ""

            include_in_spend = item.tx_type != TxType.TRANSFER_INTERNAL
            staged = StagedTransaction(
                tx_id=tx_id,
                tx_datetime_ist=item.tx_datetime_ist,
                indian_fy=fy_label,
                month_key=m_key,
                merchant_canonical=item.merchant_canonical or item.merchant_raw,
                category=item.category,
                amount_subtotal=item.amount_subtotal,
                tax_amount=item.tax_amount,
                optional_charge_amount=item.optional_charge_amount,
                amount_gross=item.amount_gross,
                amount_net=item.amount_net,
                tx_type=item.tx_type,
                payment_mode=item.payment_mode,
                account_id=item.account_id,
                payer=item.payer or logged_by,
                logged_by=logged_by,
                order_or_bill_id=item.order_or_bill_id,
                ticket_or_ref_nos=item.ticket_or_ref_nos,
                drive_file_url=drive_file_url,
                is_reimbursable=item.is_reimbursable,
                include_in_spend=include_in_spend,
                status=status,
                clarification_reason=reason,
                merged_raw_event_ids=[raw_event_id],
                notes=item.notes,
                updated_at_ist=format_ist(),
            )
            self.repo.append_staged_transaction(staged)
            tx_ids.append(tx_id)

        if stored_items:
            self.repo.append_extracted_items(stored_items)

        raw_event.parse_tier = parse_tier
        raw_event.status = RawEventStatus.PARSED
        self.repo.update_raw_event(raw_event)

        self.repo.append_audit_log(
            AuditLogEntry(
                log_id=f"aud-{uuid.uuid4().hex[:10]}",
                timestamp_ist=now_str,
                component="expense-api",
                action="INGEST_PARSED",
                raw_event_id=raw_event_id,
                tx_id=",".join(tx_ids),
                gemini_tokens_in=tokens_in,
                gemini_tokens_out=tokens_out,
                est_cost_usd=est_cost,
                dedup_outcome="NONE",
                status="OK",
                details=f"tier={parse_tier} items={len(tx_ids)}",
            )
        )
        log_event(
            logger,
            "ingest_parsed",
            raw_event_id=raw_event_id,
            tx_id=",".join(tx_ids),
            gemini_tokens_in=tokens_in,
            gemini_tokens_out=tokens_out,
            est_cost_usd=est_cost,
            dedup_outcome="NONE",
        )

        ranked = rank_accounts(
            accounts=accounts,
            owner=logged_by,
            sender=request.sender_or_origin,
            text=request.raw_text,
            payment_mode=extracted_items[0].payment_mode if extracted_items else None,
        )[:4]

        final_status = (
            TxStatus.PENDING_CLARIFICATION.value
            if clarification_needed
            else TxStatus.CONFIRMED.value
        )
        return IngestResponse(
            raw_event_id=raw_event_id,
            tx_ids=tx_ids,
            status=final_status,
            clarification_needed=clarification_needed,
            clarification_reason=clarification_reason,
            ranked_accounts=ranked,
            dedup_outcome="NONE",
        )
