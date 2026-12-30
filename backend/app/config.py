"""Configuration loaded from environment variables (with Secret Manager env mounts in Cloud Run)."""

from __future__ import annotations

import json
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "development"
    storage_backend: str = "memory"  # "memory" | "sheets"

    gcp_project_id: str = ""
    gcp_region: str = "asia-south1"
    spreadsheet_id: str = ""
    drive_folder_id: str = ""

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_decision_model: str = "gemini-decision-2"

    # Family business members (p1=Pratyush, p2=Utkarsh, p3=Dipashri)
    members_json: str = '{"p1":"Pratyush","p2":"Utkarsh","p3":"Dipashri"}'

    # Per-device Bearer token -> member_id map (loaded from Secret Manager in prod)
    device_tokens_json: str = '{"dev-token-p1":"p1","dev-token-p2":"p2","dev-token-p3":"p3"}'

    # Minimum 1 full year (365 days) retention for Indian year-end tax filing audit trail.
    raw_sms_retention_days: int = Field(default=400, ge=365)

    # Gmail poller (sub-INR 500 bank alert fallback for RBI Jan 2027 SMS cutoff)
    gmail_oauth_refresh_token: str = ""
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_alert_senders: str = "alerts@hdfcbank.net,alerts@icicibank.com,noreply@idfcfirstbank.com"

    # Self-hosted OTA metadata
    ota_latest_version_code: int = 9
    ota_latest_version_name: str = "1.1.7"
    ota_download_url: str = (
        "https://github.com/pratyush103/ExpenseTracker/releases/download/v1.1.7-test.1/app-release.apk"
    )
    ota_sha256: str = "e1af9f52b379f658e2bf3f5b98924f168950f06c1c7e5e772fd42df250380f49"
    ota_release_notes: str = (
        "Paytm Travel & transit now map to Transport, replaced Travel & Lodging with Lodging "
        "(for hotels/stays), expanded Indian merchant keywords + /recategorize-misc, and cleaned up "
        "Which Account? to strip redundant member prefixes and filter by selected payer."
    )

    # Limits
    max_upload_bytes: int = 12 * 1024 * 1024  # 12 MiB
    metadata_cache_ttl_seconds: int = 300

    @field_validator("raw_sms_retention_days")
    @classmethod
    def enforce_min_tax_retention(cls, v: int) -> int:
        if v < 365:
            raise ValueError("raw_sms_retention_days must be >= 365 for year-end tax filing.")
        return v

    @property
    def members(self) -> dict[str, str]:
        data = json.loads(self.members_json)
        return {str(k): str(v) for k, v in data.items()}

    @property
    def device_tokens(self) -> dict[str, str]:
        data = json.loads(self.device_tokens_json)
        return {str(k): str(v) for k, v in data.items()}

    @property
    def gmail_sender_list(self) -> list[str]:
        return [s.strip().lower() for s in self.gmail_alert_senders.split(",") if s.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
