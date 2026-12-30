"""ETag-cached metadata routers: GET/POST /api/accounts and GET /api/categories."""

from __future__ import annotations

import hashlib
import json
import re

from fastapi import APIRouter, Depends, Request, Response, status

from app.auth import get_current_member
from app.models.schemas import (
    AccountRecord,
    AppConfigResponse,
    CategoryRecord,
    CreateAccountRequest,
)

router = APIRouter(prefix="/api", tags=["metadata"])


def _compute_etag(payload: list[dict]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f'"{hashlib.sha256(raw).hexdigest()[:20]}"'


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


@router.get("/accounts", response_model=list[AccountRecord])
def list_accounts(
    request: Request,
    response: Response,
    _member: str = Depends(get_current_member),
):
    accounts = request.app.state.repo.get_accounts()
    etag = _compute_etag([a.model_dump() for a in accounts])
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "private, max-age=300"
    return accounts


@router.post("/accounts", response_model=AccountRecord, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: CreateAccountRequest,
    request: Request,
    _member: str = Depends(get_current_member),
) -> AccountRecord:
    owner_slug = _slugify(payload.owner) or "shared"
    name_slug = _slugify(payload.display_name)[:28] or "account"
    mode_slug = _slugify(payload.payment_mode.value)
    last4_clean = re.sub(r"[^a-z0-9]", "", payload.last4.strip())[-4:]
    id_parts = [owner_slug, name_slug, mode_slug]
    if last4_clean and last4_clean not in name_slug:
        id_parts.append(last4_clean)
    account_id = "_".join(id_parts)

    tokens = [t.strip().lower() for t in payload.match_tokens if t.strip()]
    if last4_clean and last4_clean not in tokens:
        tokens.append(last4_clean)
    if payload.bank_or_issuer.strip():
        bank_tok = payload.bank_or_issuer.strip().lower()
        if bank_tok not in tokens:
            tokens.append(bank_tok)

    record = AccountRecord(
        account_id=account_id,
        display_name=payload.display_name.strip(),
        owner=owner_slug,
        payment_mode=payload.payment_mode.value,
        bank_or_issuer=payload.bank_or_issuer.strip(),
        last4=last4_clean,
        dlt_senders=[s.strip().upper() for s in payload.dlt_senders if s.strip()],
        match_tokens=tokens,
        is_active=True,
        priority_rank=20,
    )
    return request.app.state.repo.append_account(record)


@router.get("/categories", response_model=list[CategoryRecord])
def list_categories(
    request: Request,
    response: Response,
    _member: str = Depends(get_current_member),
):
    categories = request.app.state.repo.get_categories()
    etag = _compute_etag([c.model_dump() for c in categories])
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "private, max-age=300"
    return categories


@router.get("/config", response_model=AppConfigResponse)
def get_app_config(
    request: Request,
    _member: str = Depends(get_current_member),
) -> AppConfigResponse:
    settings = request.app.state.settings
    sheet_url = (
        f"https://docs.google.com/spreadsheets/d/{settings.spreadsheet_id}/edit"
        if settings.spreadsheet_id
        else ""
    )
    drive_folder_url = (
        f"https://drive.google.com/drive/folders/{settings.drive_folder_id}"
        if settings.drive_folder_id
        else ""
    )
    return AppConfigResponse(sheet_url=sheet_url, drive_folder_url=drive_folder_url)
