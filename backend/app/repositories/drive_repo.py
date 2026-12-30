"""Google Drive / GCS archival repository for receipt images and PDF invoices."""

from __future__ import annotations

import base64
import io
import re
import threading
import uuid
from abc import ABC, abstractmethod
from typing import Any

import httpx


def _sanitize_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "receipt").strip()).strip("._")
    return clean[:120] or "receipt"


class BaseDriveRepository(ABC):
    @abstractmethod
    def upload_receipt(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        """Return (drive_file_id, drive_file_url)."""

    def download_receipt(self, file_id: str) -> tuple[bytes, str, str] | None:
        """Optional: return (file_bytes, mime_type, file_name) or None if unavailable."""
        return None


class NoopDriveRepository(BaseDriveRepository):
    def __init__(self) -> None:
        self._store: dict[str, tuple[bytes, str, str]] = {}

    def upload_receipt(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        fake_id = f"local-{abs(hash((file_name, len(file_bytes)))) % 100000}"
        self._store[fake_id] = (file_bytes, mime_type, file_name)
        return fake_id, f"https://drive.google.com/file/d/{fake_id}/view"

    def download_receipt(self, file_id: str) -> tuple[bytes, str, str] | None:
        return self._store.get(file_id)


class GoogleDriveRepository(BaseDriveRepository):
    """Archives receipts using:
    1. Personal Google Apps Script Web App bridge (writes directly under user's Drive quota),
    2. Drive API v3 (OAuth user refresh token if configured, else ADC / Shared Drive),
    3. Optional Google Cloud Storage bucket fallback (`gcs:<object_name>`).
    """

    def __init__(
        self,
        folder_id: str,
        webhook_url: str = "",
        webhook_secret: str = "",
        oauth_refresh_token: str = "",
        oauth_client_id: str = "",
        oauth_client_secret: str = "",
        gcs_bucket: str = "",
    ) -> None:
        import google.auth
        from google.oauth2.credentials import Credentials

        self.folder_id = folder_id
        self.webhook_url = webhook_url.strip()
        self.webhook_secret = webhook_secret.strip()
        self.gcs_bucket = gcs_bucket.strip()

        if oauth_refresh_token and oauth_client_id and oauth_client_secret:
            self._creds = Credentials(
                token=None,
                refresh_token=oauth_refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=oauth_client_id,
                client_secret=oauth_client_secret,
                scopes=["https://www.googleapis.com/auth/drive.file"],
            )
            self._gcs_creds, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/devstorage.read_write"]
            )
        else:
            scopes = ["https://www.googleapis.com/auth/drive.file"]
            if self.gcs_bucket:
                scopes.append("https://www.googleapis.com/auth/devstorage.read_write")
            creds, _ = google.auth.default(scopes=scopes)
            self._creds = creds
            self._gcs_creds = creds
        self._local = threading.local()

    @property
    def _drive(self) -> Any:
        from googleapiclient.discovery import build

        client = getattr(self._local, "drive", None)
        if client is None:
            client = build("drive", "v3", credentials=self._creds, cache_discovery=False)
            self._local.drive = client
        return client

    @property
    def _storage(self) -> Any:
        from googleapiclient.discovery import build

        client = getattr(self._local, "storage", None)
        if client is None:
            client = build("storage", "v1", credentials=self._gcs_creds, cache_discovery=False)
            self._local.storage = client
        return client

    def _upload_via_webhook(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        resp = httpx.post(
            self.webhook_url,
            json={
                "secret": self.webhook_secret,
                "folder_id": self.folder_id,
                "file_name": file_name,
                "mime_type": mime_type,
                "content_base64": base64.b64encode(file_bytes).decode("ascii"),
            },
            follow_redirects=True,
            timeout=45.0,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"Drive webhook error: {data['error']}")
        file_id = str(data["file_id"])
        url = str(data.get("web_view_link") or f"https://drive.google.com/file/d/{file_id}/view")
        return file_id, url

    def _upload_via_drive_api(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(file_bytes), mimetype=mime_type, resumable=False)
        created = (
            self._drive.files()
            .create(
                body={"name": file_name, "parents": [self.folder_id]},
                media_body=media,
                fields="id, webViewLink",
                supportsAllDrives=True,
            )
            .execute()
        )
        file_id = str(created["id"])
        url = str(created.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view")
        return file_id, url

    def _upload_via_gcs(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        from googleapiclient.http import MediaIoBaseUpload

        safe = _sanitize_filename(file_name)
        object_name = f"receipts/{uuid.uuid4().hex[:12]}-{safe}"
        media = MediaIoBaseUpload(io.BytesIO(file_bytes), mimetype=mime_type, resumable=False)
        self._storage.objects().insert(
            bucket=self.gcs_bucket,
            name=object_name,
            body={"name": object_name, "contentType": mime_type},
            media_body=media,
        ).execute()
        return f"gcs:{object_name}", f"api://uploads/file/{object_name}"

    def upload_receipt(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        if self.webhook_url:
            return self._upload_via_webhook(file_bytes, file_name, mime_type)

        try:
            return self._upload_via_drive_api(file_bytes, file_name, mime_type)
        except Exception:
            if self.gcs_bucket:
                return self._upload_via_gcs(file_bytes, file_name, mime_type)
            raise

    def download_receipt(self, file_id: str) -> tuple[bytes, str, str] | None:
        if not file_id:
            return None
        if file_id.startswith("gcs:"):
            if not self.gcs_bucket:
                return None
            object_name = file_id[4:]
            meta = (
                self._storage.objects()
                .get(bucket=self.gcs_bucket, object=object_name)
                .execute()
            )
            content = (
                self._storage.objects()
                .get_media(bucket=self.gcs_bucket, object=object_name)
                .execute()
            )
            mime_type = str(meta.get("contentType") or "application/octet-stream")
            file_name = object_name.rsplit("/", 1)[-1]
            return bytes(content), mime_type, file_name

        meta = (
            self._drive.files()
            .get(fileId=file_id, fields="name, mimeType", supportsAllDrives=True)
            .execute()
        )
        content = (
            self._drive.files()
            .get_media(fileId=file_id, supportsAllDrives=True)
            .execute()
        )
        mime_type = str(meta.get("mimeType") or "application/octet-stream")
        file_name = str(meta.get("name") or file_id)
        return bytes(content), mime_type, file_name
