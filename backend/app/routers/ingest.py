"""POST /api/ingest router supporting JSON payloads and multipart image/PDF uploads."""

from __future__ import annotations

import base64

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import get_current_member
from app.config import Settings, get_settings
from app.models.schemas import (
    BatchIngestRequest,
    BatchIngestResponse,
    IngestRequest,
    IngestResponse,
    SourceChannel,
)
from app.services.ingest_service import IngestService

router = APIRouter(prefix="/api", tags=["ingest"])

_ALLOWED_MIME_PREFIXES = ("image/", "application/pdf", "text/plain")


@router.post("/ingest", response_model=IngestResponse)
async def ingest_expense(
    http_request: Request,
    member_id: str = Depends(get_current_member),
    settings: Settings = Depends(get_settings),
) -> IngestResponse:
    content_type = http_request.headers.get("content-type", "")

    if "multipart/form-data" in content_type:
        form = await http_request.form()
        channel_raw = str(form.get("source_channel", SourceChannel.SHARE_IMAGE.value))
        upload = form.get("file")
        file_b64: str | None = None
        file_name: str | None = None
        mime_type: str | None = None
        if upload is not None and hasattr(upload, "read"):
            data = await upload.read()
            if len(data) > settings.max_upload_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Uploaded file exceeds max allowed size.",
                )
            mime_type = str(getattr(upload, "content_type", "") or "application/octet-stream")
            if not mime_type.startswith(_ALLOWED_MIME_PREFIXES):
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail=f"Unsupported MIME type: {mime_type}",
                )
            file_name = str(getattr(upload, "filename", "receipt"))
            file_b64 = base64.b64encode(data).decode("ascii")

        amt_raw = form.get("amount_hint")
        dedup_raw = str(form.get("deduplicate_upfront", "true")).strip().lower()
        payload = IngestRequest(
            source_channel=SourceChannel(channel_raw),
            raw_text=str(form.get("raw_text", "")),
            sender_or_origin=str(form.get("sender_or_origin", "")),
            timestamp_ist=str(form.get("timestamp_ist")) if form.get("timestamp_ist") else None,
            account_hint=str(form.get("account_hint")) if form.get("account_hint") else None,
            payer_hint=str(form.get("payer_hint")) if form.get("payer_hint") else None,
            category_hint=str(form.get("category_hint")) if form.get("category_hint") else None,
            amount_hint=float(amt_raw) if amt_raw not in (None, "") else None,
            note_override=str(form.get("note_override")) if form.get("note_override") else None,
            file_name=file_name,
            mime_type=mime_type,
            file_base64=file_b64,
            deduplicate_upfront=dedup_raw not in {"false", "0", "no"},
        )
    else:
        body = await http_request.json()
        payload = IngestRequest.model_validate(body)
        if payload.file_base64:
            if len(payload.file_base64) > int(settings.max_upload_bytes * 1.4):
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Base64 payload exceeds max allowed size.",
                )
            if payload.mime_type and not payload.mime_type.startswith(_ALLOWED_MIME_PREFIXES):
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail=f"Unsupported MIME type: {payload.mime_type}",
                )

    service = IngestService(
        repo=http_request.app.state.repo,
        drive=http_request.app.state.drive,
        gemini=http_request.app.state.gemini,
        classifier=http_request.app.state.classifier,
        members=http_request.app.state.settings.members,
    )
    try:
        return service.ingest(payload, logged_by=member_id)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.post("/ingest/batch", response_model=BatchIngestResponse)
def ingest_batch(
    payload: BatchIngestRequest,
    http_request: Request,
    member_id: str = Depends(get_current_member),
) -> BatchIngestResponse:
    service = IngestService(
        repo=http_request.app.state.repo,
        drive=http_request.app.state.drive,
        gemini=http_request.app.state.gemini,
        classifier=http_request.app.state.classifier,
        members=http_request.app.state.settings.members,
    )
    return service.ingest_batch(payload.items, logged_by=member_id)
