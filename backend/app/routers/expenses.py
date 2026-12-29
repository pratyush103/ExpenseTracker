"""Expense query and clarification PATCH routers (with optimistic concurrency & SPLIT legs)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.auth import get_current_member
from app.logging_utils import format_ist
from app.models.schemas import (
    AuditLogEntry,
    ExpensePatchRequest,
    StagedTransaction,
    TxStatus,
    TxType,
)
from app.repositories import ConflictError

router = APIRouter(prefix="/api/expenses", tags=["expenses"])

_PENDING_STATUSES = {
    TxStatus.PENDING_CLARIFICATION,
    TxStatus.POSSIBLE_DUP_REVIEW,
    TxStatus.FAILED_MANUAL,
}


@router.get("/pending", response_model=list[StagedTransaction])
def get_pending_expenses(
    request: Request,
    _member: str = Depends(get_current_member),
) -> list[StagedTransaction]:
    items = request.app.state.repo.list_staged_transactions()
    pending = [tx for tx in items if tx.status in _PENDING_STATUSES]
    pending.sort(key=lambda t: t.tx_datetime_ist, reverse=True)
    return pending


@router.get("/recent", response_model=list[StagedTransaction])
def get_recent_expenses(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    _member: str = Depends(get_current_member),
) -> list[StagedTransaction]:
    items = request.app.state.repo.list_staged_transactions()
    visible = [tx for tx in items if tx.status != TxStatus.MERGED_AUTO]
    visible.sort(key=lambda t: t.tx_datetime_ist, reverse=True)
    return visible[:limit]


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
    if patch.amount_net is not None:
        updated.amount_net = round(patch.amount_net, 2)
    if patch.amount_subtotal is not None:
        updated.amount_subtotal = round(patch.amount_subtotal, 2)
    if patch.tax_amount is not None:
        updated.tax_amount = round(patch.tax_amount, 2)
    if patch.notes is not None:
        updated.notes = patch.notes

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

    repo.append_audit_log(
        AuditLogEntry(
            log_id=f"aud-{uuid.uuid4().hex[:10]}",
            timestamp_ist=now_str,
            component="expense-api",
            action="USER_PATCH",
            tx_id=tx_id,
            status="OK",
            details=f"by={member_id} status={updated.status.value}",
        )
    )
    return updated
