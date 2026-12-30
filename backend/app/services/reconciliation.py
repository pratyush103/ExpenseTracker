"""3-tier deduplication, multi-ticket guard, pre-payment waiver reconciliation, and field precedence."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime

from app.logging_utils import format_ist
from app.models.schemas import PaymentMode, StagedTransaction, TxStatus


def compute_payload_sha256(
    file_bytes: bytes | None = None,
    message_id: str | None = None,
    sender: str = "",
    raw_text: str = "",
    timestamp_ist: str = "",
) -> str:
    """Tier-1 exact duplicate hash: bytes for media, Message-ID for email, normalized body+minute for SMS."""
    if file_bytes:
        return hashlib.sha256(file_bytes).hexdigest()
    if message_id:
        return hashlib.sha256(f"email:{message_id.strip().lower()}".encode()).hexdigest()
    normalized_body = re.sub(r"\s+", " ", raw_text.strip().lower())
    minute_bucket = timestamp_ist[:16] if len(timestamp_ist) >= 16 else timestamp_ist
    seed = f"sms:{sender.strip().upper()}|{normalized_body}|{minute_bucket}"
    return hashlib.sha256(seed.encode()).hexdigest()


def _parse_dt(ts: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(ts[: len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


def _tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{3,}", text.lower())
        if t not in {"the", "and", "pvt", "ltd", "india"}
    }


def _amounts_match(a: float, b: float, tol: float = 1.0) -> bool:
    return abs(a - b) <= tol


def compute_waived_total(tx: StagedTransaction, default_gst_rate: float = 0.05) -> float | None:
    """For pre-payment bills with optional service charge, compute post-waiver total: subtotal * (1 + r_tax)."""
    if tx.optional_charge_amount <= 0 or tx.amount_subtotal <= 0:
        return None
    if tx.tax_amount > 0 and tx.amount_subtotal > 0:
        # Derive effective GST rate from printed subtotal + optional charge when tax includes SC,
        # falling back cleanly to 5% standard Indian restaurant GST if ratio looks off.
        base_with_opt = tx.amount_subtotal + tx.optional_charge_amount
        derived = tx.tax_amount / base_with_opt if base_with_opt > 0 else default_gst_rate
        r_tax = derived if 0.01 <= derived <= 0.28 else default_gst_rate
    else:
        r_tax = default_gst_rate
    return round(tx.amount_subtotal * (1.0 + r_tax), 2)


def is_multi_ticket_distinct(a: StagedTransaction, b: StagedTransaction) -> bool:
    """Tier-2 protection: same order_or_bill_id with DISTINCT ticket_or_ref_nos must NEVER collapse."""
    if not a.order_or_bill_id or not b.order_or_bill_id:
        return False
    if a.order_or_bill_id.strip().lower() != b.order_or_bill_id.strip().lower():
        return False
    if a.ticket_or_ref_nos and b.ticket_or_ref_nos:
        return a.ticket_or_ref_nos.strip().lower() != b.ticket_or_ref_nos.strip().lower()
    return False


def _is_bank_alert(tx: StagedTransaction) -> bool:
    return (
        tx.payment_mode is not None
        and tx.payment_mode != PaymentMode.CASH
        and not tx.drive_file_url
    )


def _is_receipt_or_bill(tx: StagedTransaction) -> bool:
    return bool(tx.drive_file_url) or tx.payment_mode is None or tx.optional_charge_amount > 0


def merge_transactions(target: StagedTransaction, incoming: StagedTransaction) -> StagedTransaction:
    """Merge incoming into target applying strict field precedence rules.

    - is_locked_by_user=True wins unconditionally on target.
    - Bank alerts win on amount_net, tx_datetime_ist, payment_mode, account_id.
    - Receipts/PDFs win on merchant_canonical, notes, drive_file_url, is_reimbursable, printed payer.
    """
    merged = target.model_copy(deep=True)
    for rid in incoming.merged_raw_event_ids:
        if rid not in merged.merged_raw_event_ids:
            merged.merged_raw_event_ids.append(rid)

    incoming_is_bank = _is_bank_alert(incoming)
    target_is_bank = _is_bank_alert(target)

    if not merged.is_locked_by_user:
        if incoming_is_bank and not target_is_bank:
            merged.amount_net = incoming.amount_net
            merged.tx_datetime_ist = incoming.tx_datetime_ist
            merged.payment_mode = incoming.payment_mode
            merged.account_id = incoming.account_id or merged.account_id
            merged.optional_charge_amount = (
                0.0
                if incoming.amount_net < target.amount_gross - 1.0
                else target.optional_charge_amount
            )
            # Keep receipt merchant/notes/url/payer/reimbursable
            if incoming.drive_file_url and not merged.drive_file_url:
                merged.drive_file_url = incoming.drive_file_url
        else:
            # Incoming is receipt/PDF or same tier -> enrich metadata
            if incoming.drive_file_url:
                merged.drive_file_url = incoming.drive_file_url
            if incoming.merchant_canonical and len(incoming.merchant_canonical) >= len(
                merged.merchant_canonical
            ):
                merged.merchant_canonical = incoming.merchant_canonical
            if incoming.notes and incoming.notes not in merged.notes:
                merged.notes = f"{merged.notes} | {incoming.notes}".strip(" |")
            if incoming.is_reimbursable:
                merged.is_reimbursable = True
            if incoming.order_or_bill_id and not merged.order_or_bill_id:
                merged.order_or_bill_id = incoming.order_or_bill_id
            if incoming.ticket_or_ref_nos and not merged.ticket_or_ref_nos:
                merged.ticket_or_ref_nos = incoming.ticket_or_ref_nos
            if incoming.payer and incoming.payer != "shared" and merged.payer == "shared":
                merged.payer = incoming.payer
            if incoming.payment_mode and not merged.payment_mode:
                merged.payment_mode = incoming.payment_mode
            if incoming.account_id and not merged.account_id:
                merged.account_id = incoming.account_id
            if target_is_bank and not incoming_is_bank and incoming.tax_amount > 0 and merged.tax_amount == 0:
                waived = compute_waived_total(incoming)
                if (
                    _amounts_match(merged.amount_net, incoming.amount_net)
                    or _amounts_match(merged.amount_net, incoming.amount_gross)
                    or (waived is not None and _amounts_match(merged.amount_net, waived))
                ):
                    merged.tax_amount = incoming.tax_amount
                    if incoming.amount_subtotal > 0:
                        merged.amount_subtotal = incoming.amount_subtotal

    # If merged now has both payment_mode and account_id, auto-clear pending clarification.
    if merged.payment_mode and merged.account_id:
        merged.status = TxStatus.CONFIRMED
        merged.clarification_reason = ""
    merged.updated_at_ist = format_ist()
    return merged


def find_matching_transaction_for_receipt(
    cand: StagedTransaction,
    existing_txs: list[StagedTransaction],
    exclude_tx_ids: set[str] | None = None,
) -> StagedTransaction | None:
    """Upfront deduplication: match an incoming uploaded receipt/PDF to an existing SMS/tx."""
    dt_cand = _parse_dt(cand.tx_datetime_ist)
    if dt_cand is None:
        return None
    excluded = exclude_tx_ids or set()
    waived = compute_waived_total(cand)
    cand_day = cand.tx_datetime_ist[:10]

    best: tuple[tuple[int, int, int, float], StagedTransaction] | None = None
    for existing in existing_txs:
        if existing.status == TxStatus.MERGED_AUTO or existing.tx_id in excluded:
            continue
        if set(cand.merged_raw_event_ids) & set(existing.merged_raw_event_ids):
            continue
        if is_multi_ticket_distinct(cand, existing):
            continue

        dt_ex = _parse_dt(existing.tx_datetime_ist)
        if dt_ex is None:
            continue

        amount_ok = (
            _amounts_match(existing.amount_net, cand.amount_net)
            or _amounts_match(existing.amount_net, cand.amount_gross)
            or (waived is not None and _amounts_match(existing.amount_net, waived))
        )
        if not amount_ok:
            continue

        delta_minutes = abs((dt_cand - dt_ex).total_seconds()) / 60.0
        merchant_overlap = bool(_tokens(cand.merchant_canonical) & _tokens(existing.merchant_canonical))
        same_day_bank = cand_day == existing.tx_datetime_ist[:10] and _is_bank_alert(existing)

        time_ok = (
            delta_minutes <= 30.0
            or (merchant_overlap and delta_minutes <= 1440.0)
            or same_day_bank
        )
        if not time_ok:
            continue

        # Lower tuple wins: prefer unattached -> bank alert -> merchant overlap -> closest timestamp
        score = (
            0 if not existing.drive_file_url else 1,
            0 if _is_bank_alert(existing) else 1,
            0 if merchant_overlap else 1,
            delta_minutes,
        )
        if best is None or score < best[0]:
            best = (score, existing)

    return best[1] if best is not None else None


@dataclass
class ReconcileSummary:
    merged_pairs: int = 0
    flagged_possible_dups: int = 0


def reconcile_batch(
    transactions: list[StagedTransaction],
) -> tuple[list[StagedTransaction], ReconcileSummary]:
    """Run Tier-2 & Tier-3 reconciliation across staged transactions.

    Returns updated transactions (only those mutated) and summary counts.
    """
    summary = ReconcileSummary()
    by_id = {tx.tx_id: tx.model_copy(deep=True) for tx in transactions}
    active_ids = [tx.tx_id for tx in transactions if tx.status not in {TxStatus.MERGED_AUTO}]
    mutated: set[str] = set()

    for i in range(len(active_ids)):
        id_a = active_ids[i]
        a = by_id[id_a]
        if a.status == TxStatus.MERGED_AUTO:
            continue
        dt_a = _parse_dt(a.tx_datetime_ist)
        if dt_a is None:
            continue

        for j in range(i + 1, len(active_ids)):
            id_b = active_ids[j]
            b = by_id[id_b]
            if b.status == TxStatus.MERGED_AUTO:
                continue
            dt_b = _parse_dt(b.tx_datetime_ist)
            if dt_b is None:
                continue

            # Tier-2 multi-receipt / multi-ticket guard: distinct items extracted from the
            # same uploaded photo/PDF or sharing an order ID with distinct ticket numbers must
            # NEVER be merged or flagged as possible duplicates.
            if set(a.merged_raw_event_ids) & set(b.merged_raw_event_ids):
                continue
            if is_multi_ticket_distinct(a, b):
                continue

            delta_minutes = abs((dt_a - dt_b).total_seconds()) / 60.0
            merchant_overlap = bool(_tokens(a.merchant_canonical) & _tokens(b.merchant_canonical))

            # Tier-3a: Multi-alert dedup (SMS / Push / Email within ±5 min, same amount_net)
            if (
                _is_bank_alert(a)
                and _is_bank_alert(b)
                and delta_minutes <= 5.0
                and _amounts_match(a.amount_net, b.amount_net)
                and (a.payment_mode == b.payment_mode or merchant_overlap)
            ):
                merged = merge_transactions(a, b)
                b.status = TxStatus.MERGED_AUTO
                b.include_in_spend = False
                b.clarification_reason = f"AUTO_MERGED_INTO:{a.tx_id}"
                b.updated_at_ist = format_ist()
                by_id[id_a] = merged
                by_id[id_b] = b
                a = merged
                mutated.update({id_a, id_b})
                summary.merged_pairs += 1
                continue

            # Tier-3b: Pre-payment bill + debit alert (±30 min, or ±24h with matching merchant tokens)
            one_bill_one_bank = (_is_receipt_or_bill(a) and _is_bank_alert(b)) or (
                _is_receipt_or_bill(b) and _is_bank_alert(a)
            )
            if one_bill_one_bank:
                bill, alert = (a, b) if _is_receipt_or_bill(a) else (b, a)
                window_ok = delta_minutes <= 30.0 or (merchant_overlap and delta_minutes <= 1440.0)
                if window_ok:
                    waived = compute_waived_total(bill)
                    exact_match = _amounts_match(alert.amount_net, bill.amount_gross)
                    waived_match = waived is not None and _amounts_match(alert.amount_net, waived)
                    if exact_match or waived_match:
                        keep_tx, drop_tx = (a, b) if _is_receipt_or_bill(a) else (b, a)
                        merged = merge_transactions(keep_tx, drop_tx)
                        if waived_match and not exact_match:
                            merged.notes = (
                                f"{merged.notes} | Service charge waived; matched ₹{alert.amount_net:.2f}"
                            ).strip(" |")
                        drop_tx.status = TxStatus.MERGED_AUTO
                        drop_tx.include_in_spend = False
                        drop_tx.clarification_reason = f"AUTO_MERGED_INTO:{keep_tx.tx_id}"
                        drop_tx.updated_at_ist = format_ist()
                        by_id[keep_tx.tx_id] = merged
                        by_id[drop_tx.tx_id] = drop_tx
                        a = by_id[id_a]
                        mutated.update({keep_tx.tx_id, drop_tx.tx_id})
                        summary.merged_pairs += 1
                        continue

            # Tier-3c: Ambiguous cash / null-account duplicate on same date & exact amount without ticket IDs
            same_day = a.tx_datetime_ist[:10] == b.tx_datetime_ist[:10]
            cash_or_null = a.payment_mode in {None, PaymentMode.CASH} and b.payment_mode in {
                None,
                PaymentMode.CASH,
            }
            no_unique_ids = not (
                a.order_or_bill_id
                or b.order_or_bill_id
                or a.ticket_or_ref_nos
                or b.ticket_or_ref_nos
            )
            if (
                same_day
                and cash_or_null
                and no_unique_ids
                and _amounts_match(a.amount_net, b.amount_net)
                and a.status != TxStatus.POSSIBLE_DUP_REVIEW
                and b.status != TxStatus.POSSIBLE_DUP_REVIEW
            ):
                b.status = TxStatus.POSSIBLE_DUP_REVIEW
                b.clarification_reason = f"POSSIBLE_DUP_OF:{a.tx_id}"
                b.updated_at_ist = format_ist()
                by_id[id_b] = b
                mutated.add(id_b)
                summary.flagged_possible_dups += 1

    return [by_id[tid] for tid in mutated], summary
