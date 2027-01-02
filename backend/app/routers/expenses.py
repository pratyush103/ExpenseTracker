"""Expense query and clarification PATCH routers (with optimistic concurrency & SPLIT legs)."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.auth import get_current_member
from app.config import Settings, get_settings
from app.logging_utils import format_ist, get_logger, indian_fy, log_event, month_key
from app.models.schemas import (
    AccountRecord,
    AttachDocumentRequest,
    AuditLogEntry,
    ExpensePatchRequest,
    RawEventRecord,
    RawEventStatus,
    RecategorizeResponse,
    ReparsePendingResponse,
    SourceChannel,
    StagedTransaction,
    SupportingDocument,
    TxStatus,
    TxType,
    UploadHistoryItem,
    UploadLinkedTransaction,
)
from app.repositories import ConflictError
from app.services.decision_classifier import (
    ClassificationItem,
    is_propagatable_merchant,
    match_exact_merchant_rule,
    normalize_merchant_key,
)
from app.services.tier1_parser import (
    build_auto_account,
    classify_non_expense_financial_sms,
    detect_category,
    is_incoming_credit_only,
    parse_tier1_sms,
)

logger = get_logger("app.expenses")
router = APIRouter(prefix="/api/expenses", tags=["expenses"])

_PENDING_STATUSES = {
    TxStatus.PENDING_CLARIFICATION,
    TxStatus.POSSIBLE_DUP_REVIEW,
    TxStatus.FAILED_MANUAL,
}


def _parse_sort_dt(ts: str) -> datetime:
    clean = (ts or "").strip()
    if not clean:
        return datetime.min
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean[:19], fmt)
        except ValueError:
            continue
    return datetime.min


@router.get("/pending", response_model=list[StagedTransaction])
def get_pending_expenses(
    request: Request,
    _member: str = Depends(get_current_member),
) -> list[StagedTransaction]:
    items = request.app.state.repo.list_staged_transactions()
    pending = [tx for tx in items if tx.status in _PENDING_STATUSES]
    pending.sort(key=lambda t: _parse_sort_dt(t.tx_datetime_ist), reverse=True)
    return pending


_UPLOAD_CHANNELS = {
    SourceChannel.SHARE_IMAGE,
    SourceChannel.SHARE_PDF,
    SourceChannel.SHARE_TEXT,
}


def _matches_search_query(tx: StagedTransaction, tokens: list[str]) -> bool:
    if not tokens:
        return True
    haystack = (
        f"{tx.merchant_canonical} {tx.category} {tx.notes} "
        f"{tx.account_id or ''} {tx.payer} {tx.tx_datetime_ist} "
        f"{tx.amount_net:.2f} {tx.amount_net:g}"
    ).lower()
    return all(tok in haystack for tok in tokens)


def _resolve_drive_url(ev_raw_id: str, drive_file_id: str, drive_file_url: str) -> str:
    clean = (drive_file_url or "").strip()
    if clean and not clean.startswith("api://"):
        return clean
    if (drive_file_id or "").startswith("gcs:") or clean.startswith("api://"):
        return f"/api/expenses/uploads/{ev_raw_id}/file"
    return clean


@router.get("/recent", response_model=list[StagedTransaction])
def get_recent_expenses(
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    fy: str | None = Query(default=None),
    month: str | None = Query(default=None),
    start_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    category: str | None = Query(default=None),
    payer: str | None = Query(default=None),
    q: str | None = Query(default=None),
    sort_by: str = Query(default="date", pattern="^(date|amount|alpha)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    _member: str = Depends(get_current_member),
    settings: Settings = Depends(get_settings),
) -> list[StagedTransaction]:
    items = request.app.state.repo.list_staged_transactions()
    use_custom_range = bool(start_date or end_date)
    payer_filter = payer.strip().lower() if payer and payer.strip() else None
    query_tokens = [tok for tok in (q or "").strip().lower().split() if tok]
    visible = [
        tx
        for tx in items
        if tx.status != TxStatus.MERGED_AUTO
        and (
            (tx.tx_datetime_ist[:10] >= start_date if start_date else True)
            and (tx.tx_datetime_ist[:10] <= end_date if end_date else True)
            if use_custom_range
            else (
                (tx.indian_fy == fy if fy else True)
                and (tx.month_key == month if month else True)
            )
        )
        and (tx.category.lower() == category.lower() if category else True)
        and (
            True
            if payer_filter is None
            else (
                (tx.payer not in settings.members)
                if payer_filter == "shared"
                else ((tx.payer or "").strip().lower() == payer_filter)
            )
        )
        and _matches_search_query(tx, query_tokens)
    ]
    if sort_by == "amount":
        visible.sort(
            key=lambda t: (
                -t.amount_net if t.tx_type == TxType.REFUND else t.amount_net,
                _parse_sort_dt(t.tx_datetime_ist),
            ),
            reverse=(sort_dir == "desc"),
        )
    elif sort_by == "alpha":
        visible.sort(
            key=lambda t: (
                (t.merchant_canonical or "").strip().lower(),
                _parse_sort_dt(t.tx_datetime_ist),
            ),
            reverse=(sort_dir == "desc"),
        )
    else:
        visible.sort(
            key=lambda t: _parse_sort_dt(t.tx_datetime_ist),
            reverse=(sort_dir == "desc"),
        )
    return visible[offset : offset + limit]


@router.get("/uploads", response_model=list[UploadHistoryItem])
def get_upload_history(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    _member: str = Depends(get_current_member),
) -> list[UploadHistoryItem]:
    repo = request.app.state.repo
    raw_events = repo.list_raw_events()
    staged_items = repo.list_staged_transactions()

    txs_by_raw_id: dict[str, list[StagedTransaction]] = {}
    for tx in staged_items:
        for rid in tx.merged_raw_event_ids:
            txs_by_raw_id.setdefault(rid, []).append(tx)

    uploads: list[UploadHistoryItem] = []
    for ev in raw_events:
        if ev.source_channel not in _UPLOAD_CHANNELS and not ev.drive_file_url.strip():
            continue
        all_linked = txs_by_raw_id.get(ev.raw_event_id, [])
        active_linked = [t for t in all_linked if t.status != TxStatus.MERGED_AUTO]
        chosen = active_linked if active_linked else all_linked
        chosen.sort(key=lambda t: _parse_sort_dt(t.tx_datetime_ist), reverse=True)
        first = chosen[0] if chosen else None

        linked_models = [
            UploadLinkedTransaction(
                tx_id=t.tx_id,
                merchant_canonical=t.merchant_canonical,
                amount_net=t.amount_net,
                category=t.category,
                status=t.status,
                tx_datetime_ist=t.tx_datetime_ist,
            )
            for t in chosen
        ]
        total_amount = round(sum(t.amount_net for t in chosen), 2) if chosen else None
        resolved_url = _resolve_drive_url(
            ev.raw_event_id,
            ev.drive_file_id,
            ev.drive_file_url or (first.drive_file_url if first else ""),
        )

        uploads.append(
            UploadHistoryItem(
                raw_event_id=ev.raw_event_id,
                received_at_ist=ev.received_at_ist,
                source_channel=ev.source_channel,
                logged_by=ev.logged_by,
                file_name=ev.sender_or_origin.strip(),
                raw_text=ev.raw_text,
                drive_file_url=resolved_url,
                parse_tier=ev.parse_tier,
                status=ev.status,
                error_message=ev.error_message,
                tx_id=first.tx_id if first else None,
                merchant_canonical=first.merchant_canonical if first else None,
                amount_net=first.amount_net if first else None,
                category=first.category if first else None,
                tx_status=first.status if first else None,
                tx_ids=[t.tx_id for t in chosen],
                tx_count=len(chosen),
                total_amount_net=total_amount,
                linked_transactions=linked_models,
            )
        )
    uploads.sort(key=lambda u: _parse_sort_dt(u.received_at_ist), reverse=True)
    return uploads[:limit]


@router.get("/uploads/{raw_event_id}/file")
def download_upload_file(
    raw_event_id: str,
    request: Request,
    _member: str = Depends(get_current_member),
) -> Response:
    repo = request.app.state.repo
    ev = next((e for e in repo.list_raw_events() if e.raw_event_id == raw_event_id), None)
    if ev is None or not ev.drive_file_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored document not found for this upload.",
        )
    drive = getattr(request.app.state, "drive", None)
    if drive is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document storage backend is unavailable.",
        )
    fetched = drive.download_receipt(ev.drive_file_id)
    if fetched is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document bytes are unavailable in storage.",
        )
    content, mime_type, file_name = fetched
    safe_name = (ev.sender_or_origin or file_name or raw_event_id).replace('"', "_")
    return Response(
        content=content,
        media_type=mime_type,
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


def _collect_supporting_documents(
    tx: StagedTransaction,
    raw_map: dict[str, RawEventRecord],
) -> list[SupportingDocument]:
    docs: list[SupportingDocument] = []
    seen: set[str] = set()
    for rid in tx.merged_raw_event_ids:
        ev = raw_map.get(rid)
        if not ev:
            continue
        if not (ev.drive_file_url.strip() or ev.drive_file_id.strip()):
            continue
        resolved_url = _resolve_drive_url(ev.raw_event_id, ev.drive_file_id, ev.drive_file_url)
        if not resolved_url or ev.raw_event_id in seen:
            continue
        seen.add(ev.raw_event_id)
        docs.append(
            SupportingDocument(
                raw_event_id=ev.raw_event_id,
                file_name=ev.sender_or_origin.strip() or ev.raw_event_id,
                source_channel=ev.source_channel,
                received_at_ist=ev.received_at_ist,
                url=resolved_url,
                note=ev.raw_text.strip()[:200],
            )
        )
    if not docs and tx.drive_file_url.strip():
        fallback_url = tx.drive_file_url.strip()
        if fallback_url.startswith("api://") and tx.merged_raw_event_ids:
            fallback_url = f"/api/expenses/uploads/{tx.merged_raw_event_ids[0]}/file"
        docs.append(
            SupportingDocument(
                raw_event_id=tx.merged_raw_event_ids[0] if tx.merged_raw_event_ids else tx.tx_id,
                file_name="Uploaded Document",
                source_channel=SourceChannel.SHARE_IMAGE,
                received_at_ist=tx.tx_datetime_ist,
                url=fallback_url,
            )
        )
    return docs


@router.post("/{tx_id}/documents", response_model=StagedTransaction)
def attach_supporting_document(
    tx_id: str,
    payload: AttachDocumentRequest,
    request: Request,
    member_id: str = Depends(get_current_member),
) -> StagedTransaction:
    settings = request.app.state.settings
    if len(payload.file_base64) > int(settings.max_upload_bytes * 1.4):
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds max allowed size.",
        )
    mime = payload.mime_type.strip().lower()
    if not (mime.startswith("image/") or mime.startswith("application/pdf")):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported document type: {payload.mime_type}",
        )

    repo = request.app.state.repo
    tx = repo.get_staged_transaction(tx_id)
    if tx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Transaction {tx_id} not found"
        )

    try:
        file_bytes = base64.b64decode(payload.file_base64)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid base64 payload."
        ) from exc

    drive = getattr(request.app.state, "drive", None)
    if drive is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Document storage backend unavailable.",
        )
    try:
        drive_file_id, drive_file_url = drive.upload_receipt(
            file_bytes=file_bytes,
            file_name=payload.file_name.strip(),
            mime_type=mime,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Could not store document: {str(exc)[:200]}",
        ) from exc

    now_str = format_ist()
    raw_event_id = f"raw-{uuid.uuid4().hex[:10]}"
    channel = SourceChannel.SHARE_PDF if "pdf" in mime else SourceChannel.SHARE_IMAGE
    note_clean = payload.note.strip()
    ev = RawEventRecord(
        raw_event_id=raw_event_id,
        received_at_ist=now_str,
        source_channel=channel,
        logged_by=member_id,
        payload_sha256=hashlib.sha256(file_bytes).hexdigest(),
        sender_or_origin=payload.file_name.strip(),
        raw_text=note_clean,
        drive_file_id=drive_file_id,
        drive_file_url=drive_file_url,
        parse_tier="SUPPORTING_DOC",
        status=RawEventStatus.PARSED,
    )
    repo.append_raw_event(ev)

    updated = tx.model_copy(deep=True)
    if raw_event_id not in updated.merged_raw_event_ids:
        updated.merged_raw_event_ids.append(raw_event_id)
    if not updated.drive_file_url:
        updated.drive_file_url = _resolve_drive_url(raw_event_id, drive_file_id, drive_file_url)
    if note_clean and note_clean not in updated.notes:
        updated.notes = f"{updated.notes} | {note_clean}".strip(" |")
    updated.updated_at_ist = now_str
    repo.update_staged_transaction(updated)

    repo.append_audit_log(
        AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="ATTACH_DOCUMENT",
            raw_event_id=raw_event_id,
            tx_id=tx_id,
            status="OK",
            details=f"by={member_id} file={payload.file_name.strip()}",
        )
    )
    raw_map = {e.raw_event_id: e for e in repo.list_raw_events()}
    updated.supporting_documents = _collect_supporting_documents(updated, raw_map)
    return updated


@router.get("/{tx_id}", response_model=StagedTransaction)
def get_expense(
    tx_id: str,
    request: Request,
    _member: str = Depends(get_current_member),
) -> StagedTransaction:
    repo = request.app.state.repo
    tx = repo.get_staged_transaction(tx_id)
    if tx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Transaction {tx_id} not found"
        )
    raw_map = {e.raw_event_id: e for e in repo.list_raw_events()} if tx.merged_raw_event_ids else {}
    if tx.merged_raw_event_ids and (" | " not in tx.notes or not tx.drive_file_url):
        for rid in tx.merged_raw_event_ids:
            ev = raw_map.get(rid)
            if not ev:
                continue
            if not tx.drive_file_url and (ev.drive_file_url or ev.drive_file_id):
                tx.drive_file_url = _resolve_drive_url(
                    ev.raw_event_id, ev.drive_file_id, ev.drive_file_url
                )
            if " | " not in tx.notes and ev.raw_text.strip():
                snippet = " ".join(ev.raw_text.strip().split())
                tx.notes = f"{tx.notes} | {snippet}".strip(" |")
    elif tx.drive_file_url.startswith("api://") and tx.merged_raw_event_ids:
        tx.drive_file_url = f"/api/expenses/uploads/{tx.merged_raw_event_ids[0]}/file"
    tx.supporting_documents = _collect_supporting_documents(tx, raw_map)
    return tx


@router.post("/reparse-pending", response_model=ReparsePendingResponse)
def reparse_pending_expenses(
    request: Request,
    include_confirmed: bool = Query(default=False),
    payer: str | None = Query(default=None),
    member_id: str = Depends(get_current_member),
) -> ReparsePendingResponse:
    repo = request.app.state.repo
    members = request.app.state.settings.members
    raw_events = {e.raw_event_id: e for e in repo.list_raw_events()}
    staged = repo.list_staged_transactions()
    accounts = list(repo.get_accounts())
    categories = repo.get_categories()
    payer_filter = payer.strip().lower() if payer and payer.strip() else None

    new_accounts: list[AccountRecord] = []
    updates: list[StagedTransaction] = []
    updated_ids: set[str] = set()
    scanned = 0
    confirmed = 0
    updated_still_pending = 0
    dismissed_credits = 0
    dismissed_non_expense = 0
    now_str = format_ist()

    for tx in staged:
        if tx.is_locked_by_user or tx.status == TxStatus.MERGED_AUTO:
            continue
        if payer_filter and (tx.payer or "").strip().lower() != payer_filter:
            continue
        if not include_confirmed and tx.status != TxStatus.PENDING_CLARIFICATION:
            continue
        raw_ev = next(
            (
                raw_events[rid]
                for rid in tx.merged_raw_event_ids
                if rid in raw_events
                and raw_events[rid].source_channel in {SourceChannel.SMS, SourceChannel.NOTIFICATION}
            ),
            None,
        )
        if raw_ev is None or not raw_ev.raw_text.strip():
            continue

        scanned += 1
        snippet = " ".join(raw_ev.raw_text.strip().split())
        if len(snippet) > 200:
            snippet = f"{snippet[:199]}…"

        if is_incoming_credit_only(raw_ev.raw_text):
            tx.status = TxStatus.MERGED_AUTO
            tx.include_in_spend = False
            tx.clarification_reason = ""
            tx.notes = f"Auto-dismissed incoming credit | {snippet[:140]}"
            tx.updated_at_ist = now_str
            updates.append(tx)
            updated_ids.add(tx.tx_id)
            dismissed_credits += 1
            continue

        non_exp_reason = classify_non_expense_financial_sms(raw_ev.raw_text)
        if non_exp_reason is not None:
            tx.status = TxStatus.MERGED_AUTO
            tx.include_in_spend = False
            tx.clarification_reason = ""
            tx.notes = f"Non-expense financial SMS ({non_exp_reason}) | {snippet[:140]}"
            tx.updated_at_ist = now_str
            updates.append(tx)
            updated_ids.add(tx.tx_id)
            dismissed_non_expense += 1
            continue

        parsed = parse_tier1_sms(
            raw_text=raw_ev.raw_text,
            sender=raw_ev.sender_or_origin,
            logged_by=tx.logged_by,
            accounts=accounts,
            categories=categories,
            fallback_timestamp_ist=tx.tx_datetime_ist,
        )
        if parsed is None:
            continue

        if parsed.account_id is None and parsed.payment_mode is not None:
            auto_acc = build_auto_account(
                logged_by=tx.logged_by,
                sender=raw_ev.sender_or_origin,
                text=raw_ev.raw_text,
                payment_mode=parsed.payment_mode,
                member_display_name=members.get(tx.logged_by, tx.logged_by),
            )
            if auto_acc is not None:
                if not any(a.account_id == auto_acc.account_id for a in accounts):
                    accounts.append(auto_acc)
                    new_accounts.append(auto_acc)
                parsed.account_id = auto_acc.account_id

        tx.merchant_canonical = parsed.merchant_canonical or parsed.merchant_raw
        tx.category = parsed.category
        tx.payment_mode = parsed.payment_mode
        tx.account_id = parsed.account_id
        tx.tx_type = parsed.tx_type
        tx.include_in_spend = parsed.tx_type != TxType.TRANSFER_INTERNAL
        notes_val = parsed.notes
        if snippet and snippet not in notes_val:
            notes_val = f"{notes_val} | {snippet}".strip(" |")
        tx.notes = notes_val
        tx.updated_at_ist = now_str

        if tx.account_id and tx.payment_mode:
            tx.status = TxStatus.CONFIRMED
            tx.clarification_reason = ""
            confirmed += 1
        else:
            updated_still_pending += 1
        updates.append(tx)
        updated_ids.add(tx.tx_id)

    # Mark ICICI InfoBIL*BPAY / InfoBIL*ONL bank debits paired with a same-day (±1 day),
    # same-amount (±₹1) CC Bill Payment or failed bill payment as TRANSFER_INTERNAL.
    cc_bill_refs: list[tuple[str, datetime, float]] = []
    for tx in staged:
        low_notes = (tx.notes or "").lower()
        is_cc_ref = (
            tx.tx_type == TxType.TRANSFER_INTERNAL and ("card" in low_notes or "sbic" in low_notes)
        ) or ("unsuccessful" in low_notes and "bill payment" in low_notes)
        if not is_cc_ref:
            continue
        dt_ref = _parse_sort_dt(tx.tx_datetime_ist)
        if dt_ref == datetime.min:
            continue
        cc_bill_refs.append(((tx.payer or "").strip().lower(), dt_ref, round(float(tx.amount_net), 2)))

    if cc_bill_refs:
        for tx in staged:
            if tx.is_locked_by_user or tx.status == TxStatus.MERGED_AUTO:
                continue
            if tx.tx_type == TxType.TRANSFER_INTERNAL and not tx.include_in_spend:
                continue
            if payer_filter and (tx.payer or "").strip().lower() != payer_filter:
                continue
            low_notes = (tx.notes or "").lower()
            if "infobil*bpay" not in low_notes and "infobil*onl" not in low_notes:
                continue
            dt_tx = _parse_sort_dt(tx.tx_datetime_ist)
            if dt_tx == datetime.min:
                continue
            tx_payer = (tx.payer or "").strip().lower()
            tx_amt = round(float(tx.amount_net), 2)
            matched = any(
                ref_payer == tx_payer
                and abs(tx_amt - ref_amt) <= 1.0
                and abs((dt_tx - ref_dt).total_seconds()) <= 86400.0
                for ref_payer, ref_dt, ref_amt in cc_bill_refs
            )
            if matched:
                tx.tx_type = TxType.TRANSFER_INTERNAL
                tx.include_in_spend = False
                tx.merchant_canonical = "Credit Card BillPay Debit"
                tx.category = "Utilities & Bills"
                tx.updated_at_ist = now_str
                if tx.tx_id not in updated_ids:
                    updates.append(tx)
                    updated_ids.add(tx.tx_id)

    created_ids: list[str] = []
    if new_accounts:
        added = repo.append_accounts_batch(new_accounts)
        created_ids = [a.account_id for a in added]

    classifier = getattr(request.app.state, "classifier", None)
    if updates:
        cls_pending: dict[str, ClassificationItem] = {}
        txs_by_key: dict[str, list[StagedTransaction]] = {}
        for tx in updates:
            if tx.status == TxStatus.MERGED_AUTO or tx.tx_type == TxType.TRANSFER_INTERNAL:
                continue
            rule_cat = match_exact_merchant_rule(tx.merchant_canonical, categories)
            if rule_cat is not None:
                tx.category = rule_cat
                continue
            if classifier is None:
                continue
            m_key = normalize_merchant_key(tx.merchant_canonical)
            if not m_key:
                continue
            txs_by_key.setdefault(m_key, []).append(tx)
            cls_pending.setdefault(
                m_key,
                ClassificationItem(
                    key=m_key,
                    merchant=tx.merchant_canonical,
                    amount_inr=tx.amount_net,
                    context=tx.notes,
                ),
            )
        if cls_pending and classifier is not None:
            try:
                outcome = classifier.classify_batch(list(cls_pending.values()), categories)
                for m_key, cat_name in outcome.categories.items():
                    for tx in txs_by_key.get(m_key, []):
                        tx.category = cat_name
            except Exception as exc:
                log_event(
                    logger,
                    "reparse_classifier_fallback",
                    level="WARNING",
                    error=str(exc)[:200],
                )
        repo.update_staged_transactions_batch(updates)

    repo.append_audit_log(
        AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="REPARSE_PENDING",
            status="OK",
            details=(
                f"by={member_id} scanned={scanned} confirmed={confirmed} "
                f"dismissed_credits={dismissed_credits} dismissed_non_expense={dismissed_non_expense} "
                f"accounts_created={len(created_ids)}"
            ),
        )
    )
    return ReparsePendingResponse(
        scanned=scanned,
        confirmed=confirmed,
        updated_still_pending=updated_still_pending,
        dismissed_credits=dismissed_credits,
        dismissed_non_expense=dismissed_non_expense,
        accounts_created=created_ids,
    )


@router.post("/recategorize-misc", response_model=RecategorizeResponse)
def recategorize_misc_expenses(
    request: Request,
    scope: str = Query(default="misc", pattern="^(misc|all)$"),
    payer: str | None = Query(default=None),
    include_locked: bool = Query(default=False),
    member_id: str = Depends(get_current_member),
) -> RecategorizeResponse:
    repo = request.app.state.repo
    categories = repo.get_categories()
    staged = repo.list_staged_transactions()
    classifier = getattr(request.app.state, "classifier", None)
    payer_filter = payer.strip().lower() if payer and payer.strip() else None
    now_str = format_ist()

    candidates: list[StagedTransaction] = []
    for tx in staged:
        if tx.status == TxStatus.MERGED_AUTO:
            continue
        if tx.is_locked_by_user and not include_locked:
            continue
        if tx.tx_type == TxType.TRANSFER_INTERNAL:
            continue
        if payer_filter and (tx.payer or "").strip().lower() != payer_filter:
            continue
        if scope == "misc" and tx.category not in {"Misc / Uncategorized", "Travel & Lodging"}:
            continue
        candidates.append(tx)

    scanned = len(candidates)
    resolved_by_tx: dict[str, str] = {}
    pending_by_key: dict[str, ClassificationItem] = {}
    txs_by_key: dict[str, list[StagedTransaction]] = {}

    for tx in candidates:
        rule_cat = match_exact_merchant_rule(tx.merchant_canonical, categories)
        if rule_cat is not None:
            resolved_by_tx[tx.tx_id] = rule_cat
            continue
        m_key = normalize_merchant_key(tx.merchant_canonical)
        if not m_key:
            continue
        txs_by_key.setdefault(m_key, []).append(tx)
        pending_by_key.setdefault(
            m_key,
            ClassificationItem(
                key=m_key,
                merchant=tx.merchant_canonical,
                amount_inr=tx.amount_net,
                context=tx.notes,
            ),
        )

    engine = "fallback"
    tokens_in = 0
    est_cost_usd = 0.0
    if pending_by_key and classifier is not None:
        try:
            outcome = classifier.classify_batch(list(pending_by_key.values()), categories)
            engine = outcome.engine
            tokens_in = outcome.tokens_in
            est_cost_usd = outcome.est_cost_usd
            for m_key, cat_name in outcome.categories.items():
                for tx in txs_by_key.get(m_key, []):
                    resolved_by_tx[tx.tx_id] = cat_name
        except Exception as exc:
            engine = f"fallback:{type(exc).__name__}"
            log_event(
                logger,
                "recategorize_classifier_fallback",
                level="WARNING",
                error=str(exc)[:200],
            )
            for tx in candidates:
                if tx.tx_id not in resolved_by_tx:
                    resolved_by_tx[tx.tx_id] = detect_category(
                        tx.merchant_canonical, tx.notes, categories
                    )
    else:
        for tx in candidates:
            if tx.tx_id not in resolved_by_tx:
                resolved_by_tx[tx.tx_id] = detect_category(
                    tx.merchant_canonical, tx.notes, categories
                )

    updates: list[StagedTransaction] = []
    by_category: dict[str, int] = {}
    for tx in candidates:
        new_cat = resolved_by_tx.get(tx.tx_id, tx.category)
        if tx.category == "Travel & Lodging" and new_cat == "Misc / Uncategorized":
            new_cat = "Lodging"
        if new_cat != tx.category:
            tx.category = new_cat
            tx.updated_at_ist = now_str
            updates.append(tx)
            by_category[new_cat] = by_category.get(new_cat, 0) + 1

    if updates:
        repo.update_staged_transactions_batch(updates)

    repo.append_audit_log(
        AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="RECATEGORIZE_MISC",
            gemini_tokens_in=tokens_in,
            est_cost_usd=est_cost_usd,
            status="OK",
            details=(
                f"by={member_id} scope={scope} payer={payer_filter or 'all'} "
                f"include_locked={include_locked} engine={engine} scanned={scanned} "
                f"unique_merchants={len(pending_by_key)} updated={len(updates)} counts={by_category}"
            ),
        )
    )
    return RecategorizeResponse(
        scanned=scanned,
        updated=len(updates),
        by_category=by_category,
        engine=engine,
        unique_merchants=len(pending_by_key),
        tokens_in=tokens_in,
        est_cost_usd=est_cost_usd,
    )


@router.patch("/{tx_id}", response_model=StagedTransaction)
def patch_expense(
    tx_id: str,
    patch: ExpensePatchRequest,
    request: Request,
    member_id: str = Depends(get_current_member),
) -> StagedTransaction:
    repo = request.app.state.repo
    current = repo.get_staged_transaction(tx_id)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Transaction {tx_id} not found"
        )

    if current.updated_at_ist != patch.updated_at_ist:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Transaction was modified concurrently. Refresh and retry.",
                "latest": current.model_dump(),
            },
        )

    now_str = format_ist()

    # Handle balanced SPLIT tender mutations.
    if patch.split_legs:
        legs_total = round(sum(leg.amount_net for leg in patch.split_legs), 2)
        target_total = round(
            patch.amount_net if patch.amount_net is not None else current.amount_net, 2
        )
        if abs(legs_total - target_total) > 0.01:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Split legs sum ({legs_total:.2f}) must equal transaction total ({target_total:.2f}).",
            )
        split_group_id = f"grp-{uuid.uuid4().hex[:8]}"
        first_leg = patch.split_legs[0]
        updated = current.model_copy(deep=True)
        updated.split_group_id = split_group_id
        updated.tx_type = TxType.SPLIT
        updated.account_id = first_leg.account_id
        updated.payment_mode = first_leg.payment_mode
        updated.payer = first_leg.payer or patch.payer or current.payer
        updated.amount_net = round(first_leg.amount_net, 2)
        updated.status = TxStatus.CONFIRMED
        updated.clarification_reason = ""
        updated.is_locked_by_user = True
        updated.updated_at_ist = now_str
        repo.update_staged_transaction(updated, expected_updated_at_ist=patch.updated_at_ist)

        for leg in patch.split_legs[1:]:
            extra = current.model_copy(deep=True)
            extra.tx_id = f"tx-{uuid.uuid4().hex[:10]}"
            extra.split_group_id = split_group_id
            extra.tx_type = TxType.SPLIT
            extra.account_id = leg.account_id
            extra.payment_mode = leg.payment_mode
            extra.payer = leg.payer or patch.payer or current.payer
            extra.amount_net = round(leg.amount_net, 2)
            extra.amount_subtotal = round(leg.amount_net, 2)
            extra.tax_amount = 0.0
            extra.notes = leg.notes or current.notes
            extra.status = TxStatus.CONFIRMED
            extra.clarification_reason = ""
            extra.is_locked_by_user = True
            extra.updated_at_ist = now_str
            repo.append_staged_transaction(extra)
        return updated

    updated = current.model_copy(deep=True)
    if patch.account_id is not None:
        updated.account_id = patch.account_id
    if patch.payment_mode is not None:
        updated.payment_mode = patch.payment_mode
    if patch.payer is not None:
        updated.payer = patch.payer
    if patch.category is not None:
        updated.category = patch.category
    if patch.merchant_canonical is not None:
        updated.merchant_canonical = patch.merchant_canonical
    if patch.tx_datetime_ist is not None:
        updated.tx_datetime_ist = patch.tx_datetime_ist.strip()
        dt_obj = _parse_sort_dt(updated.tx_datetime_ist)
        if dt_obj != datetime.min:
            updated.indian_fy = indian_fy(dt_obj)
            updated.month_key = month_key(dt_obj)
    if patch.amount_net is not None:
        updated.amount_net = round(patch.amount_net, 2)
    if patch.amount_subtotal is not None:
        updated.amount_subtotal = round(patch.amount_subtotal, 2)
    if patch.tax_amount is not None:
        updated.tax_amount = round(patch.tax_amount, 2)
    if patch.notes is not None:
        updated.notes = patch.notes
    if patch.include_in_spend is not None:
        updated.include_in_spend = patch.include_in_spend

    if patch.keep_both and updated.status == TxStatus.POSSIBLE_DUP_REVIEW:
        updated.status = (
            TxStatus.CONFIRMED
            if (updated.account_id and updated.payment_mode)
            else TxStatus.PENDING_CLARIFICATION
        )
        updated.clarification_reason = ""
    elif patch.status is not None:
        updated.status = patch.status
        if patch.status == TxStatus.CONFIRMED:
            updated.clarification_reason = ""
        elif patch.status == TxStatus.MERGED_AUTO:
            updated.include_in_spend = False
            updated.clarification_reason = ""
    elif (
        updated.account_id
        and updated.payment_mode
        and updated.status == TxStatus.PENDING_CLARIFICATION
    ):
        updated.status = TxStatus.CONFIRMED
        updated.clarification_reason = ""

    updated.is_locked_by_user = True
    updated.updated_at_ist = now_str

    try:
        repo.update_staged_transaction(updated, expected_updated_at_ist=patch.updated_at_ist)
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(exc),
                "latest": exc.latest.model_dump() if exc.latest else None,
            },
        ) from exc

    propagated_past = 0
    propagated_ignore = 0
    rule_saved = False
    should_propagate_cat = (
        patch.apply_to_merchant
        and patch.category is not None
        and patch.category != current.category
        and is_propagatable_merchant(updated.merchant_canonical)
    )
    should_propagate_ignore = (
        patch.apply_ignore_to_merchant
        and patch.include_in_spend is not None
        and is_propagatable_merchant(updated.merchant_canonical)
    )
    if should_propagate_cat:
        rule_saved = repo.upsert_merchant_category_rule(
            updated.merchant_canonical, updated.category
        )
    if should_propagate_cat or should_propagate_ignore:
        target_key = normalize_merchant_key(updated.merchant_canonical)
        sibling_updates: list[StagedTransaction] = []
        for other in repo.list_staged_transactions():
            if other.tx_id == tx_id or other.status == TxStatus.MERGED_AUTO:
                continue
            if normalize_merchant_key(other.merchant_canonical) != target_key:
                continue
            mutated = False
            if should_propagate_cat and other.category != updated.category:
                other.category = updated.category
                propagated_past += 1
                mutated = True
            if should_propagate_ignore and other.include_in_spend != updated.include_in_spend:
                other.include_in_spend = updated.include_in_spend
                propagated_ignore += 1
                mutated = True
            if mutated:
                other.is_locked_by_user = True
                other.updated_at_ist = now_str
                sibling_updates.append(other)
        if sibling_updates:
            repo.update_staged_transactions_batch(sibling_updates)

    repo.append_audit_log(
        AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="USER_PATCH",
            tx_id=tx_id,
            status="OK",
            details=(
                f"by={member_id} status={updated.status.value} "
                f"include_in_spend={updated.include_in_spend} "
                f"propagated_past={propagated_past} propagated_ignore={propagated_ignore} "
                f"rule_saved={rule_saved}"
            ),
        )
    )
    return updated
