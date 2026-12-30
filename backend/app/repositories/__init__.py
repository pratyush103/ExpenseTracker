"""Repository interfaces and Google Sheets / Drive error types."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.models.schemas import (
    AccountRecord,
    AuditLogEntry,
    CategoryRecord,
    RawEventRecord,
    StagedTransaction,
    StoredExtractedItem,
)


class ConflictError(RuntimeError):
    """Raised when optimistic concurrency check on updated_at_ist fails (HTTP 409)."""

    def __init__(self, message: str, latest: StagedTransaction | None = None) -> None:
        super().__init__(message)
        self.latest = latest


class LockHeldError(RuntimeError):
    """Raised when reconciler lock in 09_Audit_And_Sync_Log is already held."""


class BaseExpenseRepository(ABC):
    @abstractmethod
    def get_accounts(self) -> list[AccountRecord]: ...

    @abstractmethod
    def append_account(self, account: AccountRecord) -> AccountRecord: ...

    @abstractmethod
    def append_accounts_batch(self, accounts: list[AccountRecord]) -> list[AccountRecord]: ...

    @abstractmethod
    def get_categories(self) -> list[CategoryRecord]: ...

    @abstractmethod
    def upsert_merchant_category_rule(self, merchant_key: str, category_name: str) -> bool: ...

    @abstractmethod
    def find_raw_event_by_hash(self, payload_sha256: str) -> RawEventRecord | None: ...

    @abstractmethod
    def append_raw_event(self, event: RawEventRecord) -> None: ...

    @abstractmethod
    def append_raw_events_batch(self, events: list[RawEventRecord]) -> None: ...

    @abstractmethod
    def update_raw_event(self, event: RawEventRecord) -> None: ...

    @abstractmethod
    def list_raw_events(self) -> list[RawEventRecord]: ...

    @abstractmethod
    def delete_raw_events_before(self, cutoff_iso: str) -> int: ...

    @abstractmethod
    def append_extracted_items(self, items: list[StoredExtractedItem]) -> None: ...

    @abstractmethod
    def list_staged_transactions(self) -> list[StagedTransaction]: ...

    @abstractmethod
    def get_staged_transaction(self, tx_id: str) -> StagedTransaction | None: ...

    @abstractmethod
    def append_staged_transaction(self, tx: StagedTransaction) -> None: ...

    @abstractmethod
    def append_staged_transactions_batch(self, txs: list[StagedTransaction]) -> None: ...

    @abstractmethod
    def update_staged_transaction(
        self,
        tx: StagedTransaction,
        expected_updated_at_ist: str | None = None,
    ) -> None: ...

    @abstractmethod
    def update_staged_transactions_batch(self, txs: list[StagedTransaction]) -> int: ...

    @abstractmethod
    def append_audit_log(self, entry: AuditLogEntry) -> None: ...

    @abstractmethod
    def append_audit_logs_batch(self, entries: list[AuditLogEntry]) -> None: ...

    @abstractmethod
    def acquire_job_lock(self, lock_name: str, holder: str, ttl_seconds: int = 300) -> bool: ...

    @abstractmethod
    def release_job_lock(self, lock_name: str, holder: str) -> None: ...
