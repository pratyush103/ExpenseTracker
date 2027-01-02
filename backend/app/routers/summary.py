"""GET /api/summary router for monthly & Indian FY business taxation rollups (locked color_keys)."""

from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends, Query, Request

from app.auth import get_current_member
from app.config import Settings, get_settings
from app.logging_utils import indian_fy, month_key, now_ist
from app.models.schemas import CategoryRollup, MemberRollup, SummaryResponse, TxStatus, TxType

router = APIRouter(prefix="/api", tags=["summary"])


@router.get("/summary", response_model=SummaryResponse)
def get_summary(
    request: Request,
    month: str | None = Query(default=None, description="YYYY-MM; omit for current month"),
    fy: str | None = Query(default=None, description="Indian FY e.g. FY2026-27"),
    start_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    payer: str | None = Query(default=None, description="Optional member filter: p1/p2/p3/shared"),
    _member: str = Depends(get_current_member),
    settings: Settings = Depends(get_settings),
) -> SummaryResponse:
    repo = request.app.state.repo
    categories = {c.category_name: c for c in repo.get_categories()}
    all_txs = repo.list_staged_transactions()

    now = now_ist()
    use_custom_range = bool(start_date or end_date)
    target_fy = fy or indian_fy(now)
    target_month = None if use_custom_range else (month if month else (None if fy else month_key(now)))
    payer_filter = payer.strip().lower() if payer and payer.strip() else None

    pending_count = sum(
        1
        for tx in all_txs
        if tx.status
        in {
            TxStatus.PENDING_CLARIFICATION,
            TxStatus.POSSIBLE_DUP_REVIEW,
            TxStatus.FAILED_MANUAL,
        }
    )

    confirmed = [
        tx
        for tx in all_txs
        if tx.status == TxStatus.CONFIRMED
        and tx.include_in_spend
        and (
            (tx.tx_datetime_ist[:10] >= start_date if start_date else True)
            and (tx.tx_datetime_ist[:10] <= end_date if end_date else True)
            if use_custom_range
            else (
                (tx.indian_fy == target_fy if fy else True)
                and (tx.month_key == target_month if target_month else True)
            )
        )
    ]

    total_sub = 0.0
    total_tax = 0.0
    total_net = 0.0

    cat_totals: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"sub": 0.0, "tax": 0.0, "net": 0.0, "count": 0}
    )
    member_totals: dict[str, dict[str, float | int]] = defaultdict(
        lambda: {"sub": 0.0, "tax": 0.0, "net": 0.0, "count": 0}
    )

    for tx in confirmed:
        sign = -1.0 if tx.tx_type == TxType.REFUND else 1.0
        sub = round(sign * tx.amount_subtotal, 2)
        tax = round(sign * tx.tax_amount, 2)
        net = round(sign * tx.amount_net, 2)

        member_key = tx.payer if tx.payer in settings.members else "shared"
        mt = member_totals[member_key]
        mt["sub"] = float(mt["sub"]) + sub
        mt["tax"] = float(mt["tax"]) + tax
        mt["net"] = float(mt["net"]) + net
        mt["count"] = int(mt["count"]) + 1

        if payer_filter is not None:
            if payer_filter == "shared":
                if member_key != "shared":
                    continue
            elif member_key.lower() != payer_filter:
                continue

        total_sub += sub
        total_tax += tax
        total_net += net

        ct = cat_totals[tx.category]
        ct["sub"] = float(ct["sub"]) + sub
        ct["tax"] = float(ct["tax"]) + tax
        ct["net"] = float(ct["net"]) + net
        ct["count"] = int(ct["count"]) + 1

    by_category: list[CategoryRollup] = []
    for cat_name, totals in cat_totals.items():
        meta = categories.get(cat_name)
        by_category.append(
            CategoryRollup(
                category_id=meta.category_id if meta else "misc",
                category_name=cat_name,
                color_key=meta.color_key if meta else "cat_slate",
                light_hex=meta.light_hex if meta else "#5C6B73",
                dark_hex=meta.dark_hex if meta else "#B0BEC5",
                subtotal_inr=round(float(totals["sub"]), 2),
                tax_inr=round(float(totals["tax"]), 2),
                net_spend_inr=round(float(totals["net"]), 2),
                tx_count=int(totals["count"]),
            )
        )
    by_category.sort(key=lambda c: c.net_spend_inr, reverse=True)

    member_order = [*settings.members.keys(), "shared"]
    by_member: list[MemberRollup] = []
    for mid in member_order:
        mt = member_totals[mid]
        by_member.append(
            MemberRollup(
                member_id=mid,
                display_name=settings.members.get(mid, "Shared"),
                subtotal_inr=round(float(mt["sub"]), 2),
                tax_inr=round(float(mt["tax"]), 2),
                net_spend_inr=round(float(mt["net"]), 2),
                tx_count=int(mt["count"]),
            )
        )

    if use_custom_range:
        if start_date and end_date:
            period_label = f"{start_date} to {end_date}"
        elif start_date:
            period_label = f"From {start_date}"
        else:
            period_label = f"Through {end_date}"
    else:
        period_label = target_month or target_fy

    return SummaryResponse(
        period=period_label,
        indian_fy=target_fy,
        total_subtotal_inr=round(total_sub, 2),
        total_tax_inr=round(total_tax, 2),
        total_net_spend_inr=round(total_net, 2),
        pending_count=pending_count,
        by_category=by_category,
        by_member=by_member,
    )
