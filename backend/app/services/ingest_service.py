"""Ingestion orchestrator supporting single and batched hot paths for FastAPI & Cloud Run Jobs."""

from __future__ import annotations

import base64
import uuid

from app.logging_utils import format_ist, get_logger, indian_fy, log_event, month_key
from app.models.schemas import (
    AccountRecord,
    AuditLogEntry,
    BatchIngestResponse,
    ExtractedExpenseItem,
    IngestRequest,
    IngestResponse,
    PaymentMode,
    RawEventRecord,
    RawEventStatus,
    SourceChannel,
    StagedTransaction,
    StoredExtractedItem,
    TxPreview,
    TxStatus,
    TxType,
)
from app.repositories import BaseExpenseRepository
from app.repositories.drive_repo import BaseDriveRepository
from app.services.decision_classifier import (
    CategoryClassifierProtocol,
    ClassificationItem,
    match_exact_merchant_rule,
    normalize_merchant_key,
)
from app.services.gemini_extractor import GeminiExtractorProtocol
from app.services.reconciliation import (
    compute_payload_sha256,
    find_matching_transaction_for_receipt,
    merge_transactions,
)
from app.services.tier1_parser import (
    bind_cash_account,
    build_auto_account,
    classify_non_expense_financial_sms,
    is_incoming_credit_only,
    parse_tier1_sms,
    rank_accounts,
)

logger = get_logger("app.ingest")


def _parse_dt_for_fy(ts: str):
    from datetime import datetime

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(ts[: len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


def _snippet(text: str, limit: int = 200) -> str:
    clean = " ".join(text.strip().split())
    return clean if len(clean) <= limit else f"{clean[:limit - 1]}…"


class IngestService:
    def __init__(
        self,
        repo: BaseExpenseRepository,
        drive: BaseDriveRepository,
        gemini: GeminiExtractorProtocol | None = None,
        classifier: CategoryClassifierProtocol | None = None,
        members: dict[str, str] | None = None,
    ) -> None:
        self.repo = repo
        self.drive = drive
        self.gemini = gemini
        self.classifier = classifier
        self.members = members or {"p1": "Pratyush", "p2": "Utkarsh", "p3": "Dipashri"}

    def _classify_staged_items(
        self,
        staged_txs: list[StagedTransaction],
        stored_items: list[StoredExtractedItem],
        previews: list[TxPreview],
        categories,
        explicit_category_tx_ids: set[str] | None = None,
    ) -> tuple[int, float]:
        """Apply exact user-learned merchant rules first, then gemini-decision-2 in one batch."""
        if not staged_txs:
            return 0, 0.0

        skip_ids = explicit_category_tx_ids or set()
        pending_by_key: dict[str, ClassificationItem] = {}
        txs_by_key: dict[str, list[StagedTransaction]] = {}
        item_by_tx_id = {tx.tx_id: idx for idx, tx in enumerate(staged_txs)}
        preview_by_tx_id = {p.tx_id: p for p in previews}

        def _apply_category(tx: StagedTransaction, cat_name: str) -> None:
            tx.category = cat_name
            pos = item_by_tx_id.get(tx.tx_id)
            if pos is not None and pos < len(stored_items):
                stored_items[pos].category = cat_name
            prev = preview_by_tx_id.get(tx.tx_id)
            if prev is not None:
                prev.category = cat_name

        for tx in staged_txs:
            if tx.tx_id in skip_ids or tx.tx_type == TxType.TRANSFER_INTERNAL:
                continue
            rule_cat = match_exact_merchant_rule(tx.merchant_canonical, categories)
            if rule_cat is not None:
                _apply_category(tx, rule_cat)
                continue
            if self.classifier is None:
                continue
            m_key = normalize_merchant_key(tx.merchant_canonical)
            if not m_key:
                continue
            txs_by_key.setdefault(m_key, []).append(tx)
            if m_key not in pending_by_key:
                pending_by_key[m_key] = ClassificationItem(
                    key=m_key,
                    merchant=tx.merchant_canonical,
                    amount_inr=tx.amount_net,
                    context=tx.notes,
                )

        if not pending_by_key or self.classifier is None:
            return 0, 0.0

        try:
            outcome = self.classifier.classify_batch(list(pending_by_key.values()), categories)
            for m_key, cat_name in outcome.categories.items():
                for tx in txs_by_key.get(m_key, []):
                    _apply_category(tx, cat_name)
            return outcome.tokens_in, outcome.est_cost_usd
        except Exception as exc:
            log_event(
                logger,
                "decision_classifier_fallback",
                level="WARNING",
                error=str(exc)[:200],
            )
            return 0, 0.0

    def _prepare_single(
        self,
        request: IngestRequest,
        logged_by: str,
        accounts: list[AccountRecord],
        categories,
        batch_seen_hashes: set[str] | None = None,
        new_accounts: list[AccountRecord] | None = None,
    ) -> tuple[
        RawEventRecord,
        list[StoredExtractedItem],
        list[StagedTransaction],
        AuditLogEntry,
        list[TxPreview],
        bool,
        str,
        str,
    ]:
        """Parse and build all records in memory without issuing per-item Sheets writes."""
        now_str = request.timestamp_ist or format_ist()
        file_bytes = base64.b64decode(request.file_base64) if request.file_base64 else None
        payload_hash = compute_payload_sha256(
            file_bytes=file_bytes,
            message_id=request.message_id,
            sender=request.sender_or_origin,
            raw_text=request.raw_text,
            timestamp_ist=now_str,
        )

        origin_label = request.sender_or_origin or request.file_name or ""

        # Tier-1 exact duplicate short-circuit (against repo cache + current batch).
        existing = self.repo.find_raw_event_by_hash(payload_hash)
        is_batch_dup = batch_seen_hashes is not None and payload_hash in batch_seen_hashes
        if existing is not None or is_batch_dup:
            raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
            dup_ref = existing.raw_event_id if existing else "current-batch"
            dup_event = RawEventRecord(
                raw_event_id=raw_event_id,
                received_at_ist=now_str,
                source_channel=request.source_channel,
                logged_by=logged_by,
                payload_sha256=payload_hash,
                sender_or_origin=origin_label,
                raw_text=request.raw_text,
                parse_tier="TIER1_EXACT_DUP",
                status=RawEventStatus.SKIPPED_EXACT_DUP,
                error_message=f"Duplicate of {dup_ref}",
            )
            audit = AuditLogEntry(
                log_id=f"aud-{uuid.uuid4().hex[:10]}",
                timestamp_ist=now_str,
                component="expense-api",
                action="INGEST_SKIPPED_DUP",
                raw_event_id=raw_event_id,
                dedup_outcome="SKIPPED_EXACT_DUP",
                details=f"Matches {dup_ref}",
            )
            return dup_event, [], [], audit, [], False, "", "SKIPPED_EXACT_DUP"

        if batch_seen_hashes is not None:
            batch_seen_hashes.add(payload_hash)

        # Skip incoming credit-only SMS cleanly without invoking Gemini or creating pending noise.
        if (
            request.source_channel in {SourceChannel.SMS, SourceChannel.NOTIFICATION}
            and not file_bytes
            and is_incoming_credit_only(request.raw_text)
        ):
            raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
            skip_event = RawEventRecord(
                raw_event_id=raw_event_id,
                received_at_ist=now_str,
                source_channel=request.source_channel,
                logged_by=logged_by,
                payload_sha256=payload_hash,
                sender_or_origin=request.sender_or_origin,
                raw_text=request.raw_text,
                parse_tier="FILTER_CREDIT",
                status=RawEventStatus.SKIPPED_EXACT_DUP,
                error_message="Skipped incoming credit SMS",
            )
            audit = AuditLogEntry(
                log_id=f"aud-{uuid.uuid4().hex[:10]}",
                timestamp_ist=now_str,
                component="expense-api",
                action="INGEST_SKIPPED_CREDIT",
                raw_event_id=raw_event_id,
                dedup_outcome="SKIPPED_CREDIT",
                details="Incoming credit (non-refund)",
            )
            return skip_event, [], [], audit, [], False, "", "SKIPPED_CREDIT"

        # Skip non-expense financial notices (UPI mandates, collect requests, pre-debit, declined, due notices)
        # without invoking Gemini or polluting Pending Review.
        if (
            request.source_channel in {SourceChannel.SMS, SourceChannel.NOTIFICATION, SourceChannel.GMAIL}
            and not file_bytes
        ):
            non_exp_reason = classify_non_expense_financial_sms(request.raw_text)
            if non_exp_reason is not None:
                raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
                skip_event = RawEventRecord(
                    raw_event_id=raw_event_id,
                    received_at_ist=now_str,
                    source_channel=request.source_channel,
                    logged_by=logged_by,
                    payload_sha256=payload_hash,
                    sender_or_origin=request.sender_or_origin,
                    raw_text=request.raw_text,
                    parse_tier=f"FILTER_NON_EXPENSE:{non_exp_reason}",
                    status=RawEventStatus.SKIPPED_NON_EXPENSE,
                    error_message=f"Non-expense financial SMS ({non_exp_reason})",
                )
                audit = AuditLogEntry(
                    log_id=f"aud-{uuid.uuid4().hex[:10]}",
                    timestamp_ist=now_str,
                    component="expense-api",
                    action="INGEST_NON_EXPENSE",
                    raw_event_id=raw_event_id,
                    dedup_outcome="SKIPPED_NON_EXPENSE",
                    details=non_exp_reason,
                )
                return skip_event, [], [], audit, [], False, "", "SKIPPED_NON_EXPENSE"

        # Archive media to Drive when present (best-effort so personal Drive quota errors
        # on service accounts never block Gemini Tier-2 extraction).
        drive_file_id = ""
        drive_file_url = ""
        if file_bytes:
            file_name = request.file_name or f"receipt-{uuid.uuid4().hex[:8]}"
            mime_type = request.mime_type or "application/octet-stream"
            try:
                drive_file_id, drive_file_url = self.drive.upload_receipt(
                    file_bytes=file_bytes,
                    file_name=file_name,
                    mime_type=mime_type,
                )
            except Exception as exc:
                log_event(
                    logger,
                    "drive_upload_skipped",
                    level="WARNING",
                    file_name=file_name,
                    error=str(exc)[:200],
                )

        raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
        extracted_items: list[ExtractedExpenseItem] = []
        tokens_in = 0
        tokens_out = 0
        est_cost = 0.0
        parse_tier = "TIER1"
        raw_status = RawEventStatus.PARSED
        error_msg = ""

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
                    if t1.account_id is None and t1.payment_mode is not None:
                        auto_acc = build_auto_account(
                            logged_by=logged_by,
                            sender=request.sender_or_origin,
                            text=request.raw_text,
                            payment_mode=t1.payment_mode,
                            member_display_name=self.members.get(logged_by, logged_by),
                        )
                        if auto_acc is not None:
                            if not any(a.account_id == auto_acc.account_id for a in accounts):
                                accounts.append(auto_acc)
                                if new_accounts is not None:
                                    new_accounts.append(auto_acc)
                            t1.account_id = auto_acc.account_id
                            t1.confidence = 0.92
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
                    parse_tier = "TIER1_UNMATCHED"
                    raw_status = RawEventStatus.FAILED
                    error_msg = "No Tier-1 match and Gemini API key unavailable"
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
            failed_event = RawEventRecord(
                raw_event_id=raw_event_id,
                received_at_ist=now_str,
                source_channel=request.source_channel,
                logged_by=logged_by,
                payload_sha256=payload_hash,
                sender_or_origin=origin_label,
                raw_text=request.raw_text,
                drive_file_id=drive_file_id,
                drive_file_url=drive_file_url,
                parse_tier=parse_tier,
                status=RawEventStatus.FAILED,
                error_message=str(exc)[:300],
            )
            audit = AuditLogEntry(
                log_id=f"aud-{uuid.uuid4().hex[:10]}",
                timestamp_ist=now_str,
                component="expense-api",
                action="INGEST_FAILED",
                raw_event_id=raw_event_id,
                status="ERROR",
                details=str(exc)[:300],
            )
            return failed_event, [], [], audit, [], False, str(exc)[:300], "FAILED"

        raw_event = RawEventRecord(
            raw_event_id=raw_event_id,
            received_at_ist=now_str,
            source_channel=request.source_channel,
            logged_by=logged_by,
            payload_sha256=payload_hash,
            sender_or_origin=origin_label,
            raw_text=request.raw_text,
            drive_file_id=drive_file_id,
            drive_file_url=drive_file_url,
            parse_tier=parse_tier,
            status=raw_status,
            error_message=error_msg,
        )

        stored_items: list[StoredExtractedItem] = []
        staged_txs: list[StagedTransaction] = []
        previews: list[TxPreview] = []
        clarification_needed = False
        clarification_reason = ""
        text_preview = _snippet(request.raw_text or request.note_override or "")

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
            fallback_dt = _parse_dt_for_fy(now_str)
            fy_label = indian_fy(tx_dt_obj) if tx_dt_obj else indian_fy(fallback_dt)
            m_key = month_key(tx_dt_obj) if tx_dt_obj else month_key(fallback_dt)

            missing_tender = item.payment_mode is None or item.account_id is None
            if missing_tender:
                status = TxStatus.PENDING_CLARIFICATION
                reason = "MISSING_PAYMENT_ACCOUNT"
                clarification_needed = True
                clarification_reason = reason
            else:
                status = TxStatus.CONFIRMED
                reason = ""

            notes_with_preview = item.notes
            if item.ticket_or_ref_nos and item.ticket_or_ref_nos not in notes_with_preview:
                notes_with_preview = f"{notes_with_preview} | Ref: {item.ticket_or_ref_nos}".strip(" |")
            if text_preview and request.source_channel == SourceChannel.SMS and text_preview not in notes_with_preview:
                notes_with_preview = f"{notes_with_preview} | {text_preview}".strip(" |")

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
                include_in_spend=item.tx_type != TxType.TRANSFER_INTERNAL,
                status=status,
                clarification_reason=reason,
                merged_raw_event_ids=[raw_event_id],
                notes=notes_with_preview,
                updated_at_ist=format_ist(),
            )
            staged_txs.append(staged)
            previews.append(
                TxPreview(
                    tx_id=tx_id,
                    merchant_canonical=staged.merchant_canonical,
                    amount_net=staged.amount_net,
                    tx_datetime_ist=staged.tx_datetime_ist,
                    category=staged.category,
                    payment_mode=staged.payment_mode.value if staged.payment_mode else None,
                    raw_text_snippet=text_preview,
                )
            )

        audit = AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="INGEST_PARSED" if raw_status == RawEventStatus.PARSED else "INGEST_UNMATCHED",
            raw_event_id=raw_event_id,
            tx_id=",".join(t.tx_id for t in staged_txs),
            gemini_tokens_in=tokens_in,
            gemini_tokens_out=tokens_out,
            est_cost_usd=est_cost,
            dedup_outcome="NONE",
            status="OK" if raw_status == RawEventStatus.PARSED else "WARN",
            details=f"tier={parse_tier} items={len(staged_txs)}",
        )
        return (
            raw_event,
            stored_items,
            staged_txs,
            audit,
            previews,
            clarification_needed,
            clarification_reason,
            "NONE",
        )

    def ingest(self, request: IngestRequest, logged_by: str) -> IngestResponse:
        accounts = list(self.repo.get_accounts())
        categories = self.repo.get_categories()
        new_accounts: list[AccountRecord] = []
        (
            raw_event,
            stored_items,
            staged_txs,
            audit,
            previews,
            clarification_needed,
            clarification_reason,
            dedup_outcome,
        ) = self._prepare_single(
            request,
            logged_by,
            accounts,
            categories,
            new_accounts=new_accounts,
        )

        explicit_cat_ids = (
            {t.tx_id for t in staged_txs}
            if request.source_channel == SourceChannel.QUICK_CASH and request.category_hint
            else set()
        )
        cls_tokens, cls_cost = self._classify_staged_items(
            staged_txs, stored_items, previews, categories, explicit_cat_ids
        )
        if cls_tokens or cls_cost:
            audit.gemini_tokens_in += cls_tokens
            audit.est_cost_usd = round(audit.est_cost_usd + cls_cost, 6)

        merged_to_update: list[StagedTransaction] = []
        new_to_append: list[StagedTransaction] = staged_txs
        final_tx_ids: list[str] = [t.tx_id for t in staged_txs]

        if (
            request.deduplicate_upfront
            and request.source_channel
            in {SourceChannel.SHARE_IMAGE, SourceChannel.SHARE_PDF, SourceChannel.SHARE_TEXT}
            and staged_txs
            and dedup_outcome == "NONE"
        ):
            existing_txs = self.repo.list_staged_transactions()
            claimed_ids: set[str] = set()
            merged_to_update = []
            new_to_append = []
            final_tx_ids = []
            for cand in staged_txs:
                match = find_matching_transaction_for_receipt(
                    cand, existing_txs, exclude_tx_ids=claimed_ids
                )
                if match is not None:
                    claimed_ids.add(match.tx_id)
                    merged = merge_transactions(match, cand)
                    merged_to_update.append(merged)
                    final_tx_ids.append(merged.tx_id)
                else:
                    new_to_append.append(cand)
                    final_tx_ids.append(cand.tx_id)

            if merged_to_update:
                dedup_outcome = "LINKED_EXISTING_TX" if not new_to_append else "PARTIAL_LINKED"
                audit.dedup_outcome = dedup_outcome
                audit.tx_id = ",".join(final_tx_ids)
                clarification_needed = any(
                    t.status == TxStatus.PENDING_CLARIFICATION for t in new_to_append
                )
                if not clarification_needed:
                    clarification_reason = ""

        # Single append per tab — zero redundant update_raw_event write!
        if new_accounts:
            self.repo.append_accounts_batch(new_accounts)
        self.repo.append_raw_event(raw_event)
        if stored_items:
            self.repo.append_extracted_items(stored_items)
        if merged_to_update:
            self.repo.update_staged_transactions_batch(merged_to_update)
        if new_to_append:
            self.repo.append_staged_transactions_batch(new_to_append)
        self.repo.append_audit_log(audit)

        if dedup_outcome == "FAILED":
            raise RuntimeError(clarification_reason or "Ingestion failed")

        log_event(
            logger,
            "ingest_completed",
            raw_event_id=raw_event.raw_event_id,
            tx_id=",".join(final_tx_ids),
            dedup_outcome=dedup_outcome,
        )

        ranked = rank_accounts(
            accounts=accounts,
            owner=logged_by,
            sender=request.sender_or_origin,
            text=request.raw_text,
            payment_mode=staged_txs[0].payment_mode if staged_txs else None,
        )[:4]

        status_str = (
            raw_event.status.value
            if dedup_outcome in {"SKIPPED_EXACT_DUP", "SKIPPED_CREDIT", "SKIPPED_NON_EXPENSE"}
            else (
                "LINKED_EXISTING_TX"
                if dedup_outcome == "LINKED_EXISTING_TX"
                else (
                    TxStatus.PENDING_CLARIFICATION.value
                    if clarification_needed
                    else TxStatus.CONFIRMED.value
                )
            )
        )
        return IngestResponse(
            raw_event_id=raw_event.raw_event_id,
            tx_ids=final_tx_ids,
            status=status_str,
            clarification_needed=clarification_needed,
            clarification_reason=clarification_reason,
            ranked_accounts=ranked,
            dedup_outcome=dedup_outcome,
            previews=previews,
        )

    def ingest_batch(self, items: list[IngestRequest], logged_by: str) -> BatchIngestResponse:
        """Process up to 50 items using ONE Sheets append call per tab to stay under 60 writes/min."""
        accounts = list(self.repo.get_accounts())
        categories = self.repo.get_categories()
        seen_hashes: set[str] = set()
        new_accounts: list[AccountRecord] = []

        all_raw: list[RawEventRecord] = []
        all_items: list[StoredExtractedItem] = []
        all_staged: list[StagedTransaction] = []
        all_audits: list[AuditLogEntry] = []
        all_previews: list[TxPreview] = []
        explicit_cat_ids: set[str] = set()

        processed = 0
        skipped_dups = 0
        skipped_credits = 0
        skipped_non_expense = 0
        failed = 0
        needs_review = 0

        for req in items:
            (
                raw_event,
                stored_items,
                staged_txs,
                audit,
                previews,
                clarification_needed,
                _reason,
                dedup_outcome,
            ) = self._prepare_single(
                req,
                logged_by,
                accounts,
                categories,
                seen_hashes,
                new_accounts=new_accounts,
            )
            all_raw.append(raw_event)
            all_items.extend(stored_items)
            all_staged.extend(staged_txs)
            all_audits.append(audit)
            all_previews.extend(previews)
            if req.source_channel == SourceChannel.QUICK_CASH and req.category_hint:
                explicit_cat_ids.update(t.tx_id for t in staged_txs)

            if dedup_outcome == "SKIPPED_EXACT_DUP":
                skipped_dups += 1
            elif dedup_outcome == "SKIPPED_CREDIT":
                skipped_credits += 1
            elif dedup_outcome == "SKIPPED_NON_EXPENSE":
                skipped_non_expense += 1
            elif dedup_outcome == "FAILED":
                failed += 1
            else:
                processed += 1
                if clarification_needed:
                    needs_review += 1

        if all_staged:
            cls_tokens, cls_cost = self._classify_staged_items(
                all_staged, all_items, all_previews, categories, explicit_cat_ids
            )
            if (cls_tokens or cls_cost) and all_audits:
                all_audits[0].gemini_tokens_in += cls_tokens
                all_audits[0].est_cost_usd = round(all_audits[0].est_cost_usd + cls_cost, 6)

        if new_accounts:
            self.repo.append_accounts_batch(new_accounts)
        self.repo.append_raw_events_batch(all_raw)
        if all_items:
            self.repo.append_extracted_items(all_items)
        if all_staged:
            self.repo.append_staged_transactions_batch(all_staged)
        if all_audits:
            self.repo.append_audit_logs_batch(all_audits)

        log_event(
            logger,
            "ingest_batch_completed",
            batch_size=len(items),
            processed=processed,
            skipped_dups=skipped_dups,
            skipped_credits=skipped_credits,
            skipped_non_expense=skipped_non_expense,
            failed=failed,
            clarification_needed_count=needs_review,
        )
        return BatchIngestResponse(
            processed=processed,
            skipped_dups=skipped_dups,
            skipped_credits=skipped_credits,
            skipped_non_expense=skipped_non_expense,
            failed=failed,
            clarification_needed_count=needs_review,
            tx_ids=[t.tx_id for t in all_staged],
            previews=all_previews,
        )
