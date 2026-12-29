"""Cloud Run Job 2 (Phase 3): Gmail API poller for sub-INR 500 bank alert emails.

Mitigates the RBI Jan 1, 2027 sub-₹500 SMS cutoff by feeding unread bank alert emails
through the unified IngestService pipeline with Message-ID deduplication.
"""

from __future__ import annotations

import base64
from typing import Any

from app.config import Settings, get_settings
from app.logging_utils import get_logger, log_event
from app.models.schemas import IngestRequest, SourceChannel
from app.repositories.drive_repo import GoogleDriveRepository
from app.repositories.sheets_repo import GoogleSheetsRepository
from app.services.gemini_extractor import GeminiInteractionsExtractor
from app.services.ingest_service import IngestService

logger = get_logger("app.jobs.gmail_poller")
PROCESSED_LABEL = "Processed-Expense"


def _extract_body_text(payload: dict[str, Any]) -> str:
    body = payload.get("body", {})
    if body.get("data"):
        return base64.urlsafe_b64decode(body["data"]).decode("utf-8", errors="replace")
    for part in payload.get("parts", []):
        if part.get("mimeType") in {"text/plain", "text/html"} and part.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
    return ""


def _ensure_label(service: Any, label_name: str) -> str:
    labels = service.users().labels().list(userId="me").execute().get("labels", [])
    for lbl in labels:
        if lbl.get("name") == label_name:
            return str(lbl["id"])
    created = (
        service.users()
        .labels()
        .create(userId="me", body={"name": label_name, "labelListVisibility": "labelShow"})
        .execute()
    )
    return str(created["id"])


def poll_gmail(
    settings: Settings, ingest_service: IngestService, gmail_service: Any | None = None
) -> int:
    if gmail_service is None:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        if not settings.gmail_oauth_refresh_token:
            log_event(logger, "gmail_poller_skipped", reason="missing_refresh_token")
            return 0
        creds = Credentials(
            token=None,
            refresh_token=settings.gmail_oauth_refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.gmail_client_id,
            client_secret=settings.gmail_client_secret,
            scopes=["https://www.googleapis.com/auth/gmail.modify"],
        )
        gmail_service = build("gmail", "v1", credentials=creds, cache_discovery=False)

    senders_query = " OR ".join(f"from:{s}" for s in settings.gmail_sender_list)
    query = f"({senders_query}) is:unread -label:{PROCESSED_LABEL}"
    listing = gmail_service.users().messages().list(userId="me", q=query, maxResults=50).execute()
    messages = listing.get("messages", [])
    if not messages:
        return 0

    label_id = _ensure_label(gmail_service, PROCESSED_LABEL)
    processed = 0
    for meta in messages:
        msg = (
            gmail_service.users()
            .messages()
            .get(userId="me", id=meta["id"], format="full")
            .execute()
        )
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        body_text = _extract_body_text(msg.get("payload", {}))
        message_id = headers.get("message-id", meta["id"])
        sender = headers.get("from", "")

        ingest_service.ingest(
            IngestRequest(
                source_channel=SourceChannel.GMAIL,
                raw_text=body_text,
                sender_or_origin=sender,
                message_id=message_id,
            ),
            logged_by="shared",
        )
        gmail_service.users().messages().modify(
            userId="me",
            id=meta["id"],
            body={"addLabelIds": [label_id]},
        ).execute()
        processed += 1

    log_event(logger, "gmail_poller_completed", processed=processed)
    return processed


def main() -> None:
    settings = get_settings()
    repo = GoogleSheetsRepository(settings.spreadsheet_id)
    drive = GoogleDriveRepository(settings.drive_folder_id)
    gemini = (
        GeminiInteractionsExtractor(settings.gemini_api_key, settings.gemini_model)
        if settings.gemini_api_key
        else None
    )
    poll_gmail(settings, IngestService(repo=repo, drive=drive, gemini=gemini))


if __name__ == "__main__":
    main()
