"""Google Drive archival repository for receipt images and PDF invoices."""

from __future__ import annotations

import io
from abc import ABC, abstractmethod


class BaseDriveRepository(ABC):
    @abstractmethod
    def upload_receipt(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        """Return (drive_file_id, drive_file_url)."""


class NoopDriveRepository(BaseDriveRepository):
    def upload_receipt(
        self,
        file_bytes: bytes,
        file_name: str,
        mime_type: str,
    ) -> tuple[str, str]:
        fake_id = f"local-{abs(hash(file_name)) % 100000}"
        return fake_id, f"https://drive.google.com/file/d/{fake_id}/view"


class GoogleDriveRepository(BaseDriveRepository):
    def __init__(self, folder_id: str) -> None:
        import google.auth
        from googleapiclient.discovery import build

        self.folder_id = folder_id
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/drive.file"])
        self._drive = build("drive", "v3", credentials=creds, cache_discovery=False)

    def upload_receipt(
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
            )
            .execute()
        )
        file_id = str(created["id"])
        url = str(created.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view")
        return file_id, url
