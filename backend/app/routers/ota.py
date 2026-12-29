"""GET /api/ota/version router for self-hosted APK OTA updates."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth import get_current_member
from app.config import Settings, get_settings
from app.models.schemas import OtaVersionResponse

router = APIRouter(prefix="/api/ota", tags=["ota"])


@router.get("/version", response_model=OtaVersionResponse)
def get_ota_version(
    _member: str = Depends(get_current_member),
    settings: Settings = Depends(get_settings),
) -> OtaVersionResponse:
    return OtaVersionResponse(
        version_code=settings.ota_latest_version_code,
        version_name=settings.ota_latest_version_name,
        download_url=settings.ota_download_url,
        sha256=settings.ota_sha256,
        release_notes=settings.ota_release_notes,
    )
