"""ETag-cached metadata routers: GET /api/accounts and GET /api/categories."""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, Request, Response, status

from app.auth import get_current_member
from app.models.schemas import AccountRecord, CategoryRecord

router = APIRouter(prefix="/api", tags=["metadata"])


def _compute_etag(payload: list[dict]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f'"{hashlib.sha256(raw).hexdigest()[:20]}"'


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
