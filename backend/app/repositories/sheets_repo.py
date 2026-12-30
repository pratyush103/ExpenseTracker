"""Google Sheets API v4 repository using batchGet/batchUpdate and row-index-independent lookups.

No row indices are cached across calls. Updates resolve rows by scanning tx_id/raw_event_id.
"""

from __future__ import annotations

import ssl
import threading
import time
from typing import Any

from app.logging_utils import format_ist
from app.models.schemas import (
    AccountRecord,
    AuditLogEntry,
    CategoryRecord,
    PaymentMode,
    RawEventRecord,
    RawEventStatus,
    SourceChannel,
    StagedTransaction,
    StoredExtractedItem,
    TxStatus,
    TxType,
)
from app.repositories import BaseExpenseRepository, ConflictError
from app.services.decision_classifier import is_propagatable_merchant, normalize_merchant_key


def _parse_bool(val: Any) -> bool:
    return str(val).strip().upper() in {"TRUE", "1", "YES"}


def _parse_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _split_csv(val: Any) -> list[str]:
    return [p.strip() for p in str(val or "").split(",") if p.strip()]


class GoogleSheetsRepository(BaseExpenseRepository):
    def __init__(self, spreadsheet_id: str, cache_ttl_seconds: int = 300) -> None:
        import google.auth

        self.spreadsheet_id = spreadsheet_id
        self.cache_ttl_seconds = cache_ttl_seconds
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self._creds = creds
        self._local = threading.local()
        self._accounts_cache: tuple[float, list[AccountRecord]] | None = None
        self._categories_cache: tuple[float, list[CategoryRecord]] | None = None
        self._staged_cache: tuple[float, list[StagedTransaction]] | None = None
        self._staged_lock = threading.RLock()
        self._raw_events_cache: tuple[float, list[RawEventRecord]] | None = None
        self._raw_lock = threading.RLock()
        self._known_hashes: set[str] | None = None

    @property
    def _sheets(self) -> Any:
        from googleapiclient.discovery import build

        client = getattr(self._local, "sheets", None)
        if client is None:
            client = build("sheets", "v4", credentials=self._creds, cache_discovery=False)
            self._local.sheets = client
        return client

    def _exec_with_retry(self, fn: Any, max_attempts: int = 5) -> Any:
        from googleapiclient.errors import HttpError

        delay = 1.0
        for attempt in range(max_attempts):
            try:
                return fn()
            except HttpError as exc:
                status = getattr(getattr(exc, "resp", None), "status", 0)
                if status in {429, 500, 502, 503} and attempt < max_attempts - 1:
                    time.sleep(delay)
                    delay = min(delay * 2.0, 16.0)
                    continue
                raise
            except (ssl.SSLError, OSError, TimeoutError):
                # Discard the thread-local httplib2 socket so the next attempt opens a fresh TLS session.
                self._local.sheets = None
                if attempt < max_attempts - 1:
                    time.sleep(delay)
                    delay = min(delay * 2.0, 8.0)
                    continue
                raise

    def _ensure_known_hashes(self) -> set[str]:
        if self._known_hashes is None:
            col = self._get_rows("'01_Raw_Events'!E2:E")
            self._known_hashes = {str(r[0]) for r in col if r and r[0]}
        return self._known_hashes

    def _get_rows(self, rng: str) -> list[list[Any]]:
        resp = self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .get(spreadsheetId=self.spreadsheet_id, range=rng)
            .execute()
        )
        return resp.get("values", [])

    def _append_rows(self, rng: str, rows: list[list[Any]]) -> None:
        if not rows:
            return
        self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .append(
                spreadsheetId=self.spreadsheet_id,
                range=rng,
                valueInputOption="USER_ENTERED",
                insertDataOption="OVERWRITE",
                body={"values": rows},
            )
            .execute()
        )

    def _find_row_number_by_id(self, tab: str, target_id: str) -> int | None:
        """Scan column A only to stay resilient against concurrent row insertions/sorts."""
        col = self._get_rows(f"'{tab}'!A2:A")
        for idx, row in enumerate(col, start=2):
            if row and str(row[0]) == target_id:
                return idx
        return None

    def _account_to_row(self, a: AccountRecord) -> list[Any]:
        return [
            a.account_id,
            a.display_name,
            a.owner,
            a.payment_mode,
            a.bank_or_issuer,
            a.last4,
            ",".join(a.dlt_senders),
            ",".join(a.match_tokens),
            a.is_active,
            a.priority_rank,
        ]

    def get_accounts(self) -> list[AccountRecord]:
        now = time.monotonic()
        if self._accounts_cache and now < self._accounts_cache[0]:
            return self._accounts_cache[1]
        rows = self._get_rows("'06_Accounts'!A2:J")
        records: list[AccountRecord] = []
        for r in rows:
            if not r or not r[0]:
                continue
            r = r + [""] * (10 - len(r))
            rec = AccountRecord(
                account_id=str(r[0]),
                display_name=str(r[1]),
                owner=str(r[2]),
                payment_mode=str(r[3]),
                bank_or_issuer=str(r[4]),
                last4=str(r[5]),
                dlt_senders=_split_csv(r[6]),
                match_tokens=_split_csv(r[7]),
                is_active=_parse_bool(r[8]) if r[8] != "" else True,
                priority_rank=int(_parse_float(r[9], 100)),
            )
            if rec.is_active:
                records.append(rec)
        self._accounts_cache = (now + self.cache_ttl_seconds, records)
        return records

    def append_account(self, account: AccountRecord) -> AccountRecord:
        added = self.append_accounts_batch([account])
        if added:
            return added[0]
        for existing in self.get_accounts():
            if existing.account_id == account.account_id:
                return existing
        return account

    def append_accounts_batch(self, accounts: list[AccountRecord]) -> list[AccountRecord]:
        if not accounts:
            return []
        existing_ids = {a.account_id for a in self.get_accounts()}
        to_add: list[AccountRecord] = []
        for acc in accounts:
            if acc.account_id not in existing_ids:
                to_add.append(acc)
                existing_ids.add(acc.account_id)
        if not to_add:
            return []
        self._append_rows("'06_Accounts'!A:J", [self._account_to_row(a) for a in to_add])
        self._accounts_cache = None
        return to_add

    def get_categories(self) -> list[CategoryRecord]:
        now = time.monotonic()
        if self._categories_cache and now < self._categories_cache[0]:
            return self._categories_cache[1]
        rows = self._get_rows("'07_Categories_And_Rules'!A2:G")
        records: list[CategoryRecord] = []
        for r in rows:
            if not r or not r[0]:
                continue
            r = r + [""] * (7 - len(r))
            records.append(
                CategoryRecord(
                    category_id=str(r[0]),
                    category_name=str(r[1]),
                    color_key=str(r[2]),
                    light_hex=str(r[3]),
                    dark_hex=str(r[4]),
                    merchant_keywords=_split_csv(r[5]),
                    default_gst_rate=_parse_float(r[6], 0.0),
                )
            )
        self._categories_cache = (now + self.cache_ttl_seconds, records)
        return records

    def upsert_merchant_category_rule(self, merchant_key: str, category_name: str) -> bool:
        key = normalize_merchant_key(merchant_key)
        if not is_propagatable_merchant(key):
            return False
        rows = self._get_rows("'07_Categories_And_Rules'!A2:G")
        target_name = category_name.strip().lower()
        target_row_idx: int | None = None
        for idx, r in enumerate(rows, start=2):
            if len(r) > 1 and str(r[1]).strip().lower() == target_name:
                target_row_idx = idx
                break
        if target_row_idx is None:
            return False

        updates: list[dict[str, Any]] = []
        for idx, r in enumerate(rows, start=2):
            if not r or not r[0]:
                continue
            r = r + [""] * (7 - len(r))
            keywords = _split_csv(r[5])
            if idx == target_row_idx:
                if not any(normalize_merchant_key(kw) == key for kw in keywords):
                    keywords.append(key)
                    updates.append(
                        {
                            "range": f"'07_Categories_And_Rules'!F{idx}",
                            "values": [[",".join(keywords)]],
                        }
                    )
            else:
                filtered = [kw for kw in keywords if normalize_merchant_key(kw) != key]
                if len(filtered) != len(keywords):
                    updates.append(
                        {
                            "range": f"'07_Categories_And_Rules'!F{idx}",
                            "values": [[",".join(filtered)]],
                        }
                    )

        if updates:
            self._exec_with_retry(
                lambda: self._sheets.spreadsheets()
                .values()
                .batchUpdate(
                    spreadsheetId=self.spreadsheet_id,
                    body={"valueInputOption": "USER_ENTERED", "data": updates},
                )
                .execute()
            )
            self._categories_cache = None
        return True

    def _raw_to_row(self, e: RawEventRecord) -> list[Any]:
        return [
            e.raw_event_id,
            e.received_at_ist,
            e.source_channel.value,
            e.logged_by,
            e.payload_sha256,
            e.sender_or_origin,
            e.raw_text,
            e.drive_file_id,
            e.drive_file_url,
            e.parse_tier,
            e.status.value,
            e.retry_count,
            e.error_message,
        ]

    def _row_to_raw(self, r: list[Any]) -> RawEventRecord:
        r = r + [""] * (13 - len(r))
        return RawEventRecord(
            raw_event_id=str(r[0]),
            received_at_ist=str(r[1]),
            source_channel=SourceChannel(str(r[2])),
            logged_by=str(r[3]),
            payload_sha256=str(r[4]),
            sender_or_origin=str(r[5]),
            raw_text=str(r[6]),
            drive_file_id=str(r[7]),
            drive_file_url=str(r[8]),
            parse_tier=str(r[9]),
            status=RawEventStatus(str(r[10])) if r[10] else RawEventStatus.RECEIVED,
            retry_count=int(_parse_float(r[11], 0)),
            error_message=str(r[12]),
        )

    def find_raw_event_by_hash(self, payload_sha256: str) -> RawEventRecord | None:
        known = self._ensure_known_hashes()
        if payload_sha256 not in known:
            return None
        return RawEventRecord(
            raw_event_id="existing-cached",
            received_at_ist=format_ist(),
            source_channel=SourceChannel.SMS,
            logged_by="cache",
            payload_sha256=payload_sha256,
            status=RawEventStatus.PARSED,
        )

    def append_raw_event(self, event: RawEventRecord) -> None:
        self._append_rows("'01_Raw_Events'!A:M", [self._raw_to_row(event)])
        self._ensure_known_hashes().add(event.payload_sha256)
        with self._raw_lock:
            self._raw_events_cache = None

    def append_raw_events_batch(self, events: list[RawEventRecord]) -> None:
        if not events:
            return
        self._append_rows("'01_Raw_Events'!A:M", [self._raw_to_row(e) for e in events])
        known = self._ensure_known_hashes()
        for e in events:
            known.add(e.payload_sha256)
        with self._raw_lock:
            self._raw_events_cache = None

    def update_raw_event(self, event: RawEventRecord) -> None:
        row_num = self._find_row_number_by_id("01_Raw_Events", event.raw_event_id)
        if row_num is None:
            raise KeyError(f"Raw event {event.raw_event_id} not found")
        self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={
                    "valueInputOption": "USER_ENTERED",
                    "data": [
                        {
                            "range": f"'01_Raw_Events'!A{row_num}:M{row_num}",
                            "values": [self._raw_to_row(event)],
                        }
                    ],
                },
            )
            .execute()
        )
        with self._raw_lock:
            self._raw_events_cache = None

    def list_raw_events(self) -> list[RawEventRecord]:
        now = time.monotonic()
        with self._raw_lock:
            if self._raw_events_cache and now < self._raw_events_cache[0]:
                return [ev.model_copy(deep=True) for ev in self._raw_events_cache[1]]
        parsed = [self._row_to_raw(r) for r in self._get_rows("'01_Raw_Events'!A2:M") if r and r[0]]
        with self._raw_lock:
            self._raw_events_cache = (time.monotonic() + 30.0, parsed)
            return [ev.model_copy(deep=True) for ev in parsed]

    def delete_raw_events_before(self, cutoff_iso: str) -> int:
        # Soft-retention policy: clear raw_text bodies older than cutoff_iso while keeping audit metadata.
        events = self.list_raw_events()
        updated = 0
        data: list[dict[str, Any]] = []
        for idx, ev in enumerate(events, start=2):
            if ev.received_at_ist < cutoff_iso and ev.raw_text:
                ev.raw_text = "[PURGED_PAST_RETENTION]"
                data.append({"range": f"'01_Raw_Events'!G{idx}", "values": [[ev.raw_text]]})
                updated += 1
        if data:
            self._exec_with_retry(
                lambda: self._sheets.spreadsheets()
                .values()
                .batchUpdate(
                    spreadsheetId=self.spreadsheet_id,
                    body={"valueInputOption": "USER_ENTERED", "data": data},
                )
                .execute()
            )
            with self._raw_lock:
                self._raw_events_cache = None
        return updated

    def append_extracted_items(self, items: list[StoredExtractedItem]) -> None:
        rows = [
            [
                i.item_id,
                i.raw_event_id,
                i.tx_datetime_ist,
                i.merchant_raw,
                i.merchant_canonical,
                i.category,
                i.amount_subtotal,
                i.tax_amount,
                i.optional_charge_amount,
                i.amount_gross,
                i.amount_net,
                i.payment_mode.value if i.payment_mode else "",
                i.account_id or "",
                i.payer or "",
                i.order_or_bill_id or "",
                i.ticket_or_ref_nos or "",
                i.tx_type.value,
                i.is_reimbursable,
                i.notes,
                i.confidence,
            ]
            for i in items
        ]
        self._append_rows("'02_Extracted_Items'!A:T", rows)

    def _tx_to_row(self, tx: StagedTransaction) -> list[Any]:
        return [
            tx.tx_id,
            tx.tx_datetime_ist,
            tx.indian_fy,
            tx.month_key,
            tx.merchant_canonical,
            tx.category,
            tx.amount_subtotal,
            tx.tax_amount,
            tx.optional_charge_amount,
            tx.amount_gross,
            tx.amount_net,
            tx.tx_type.value,
            tx.payment_mode.value if tx.payment_mode else "",
            tx.account_id or "",
            tx.payer,
            tx.logged_by,
            tx.order_or_bill_id or "",
            tx.ticket_or_ref_nos or "",
            tx.drive_file_url,
            tx.is_reimbursable,
            tx.include_in_spend,
            tx.split_group_id or "",
            tx.status.value,
            tx.clarification_reason,
            tx.is_locked_by_user,
            ",".join(tx.merged_raw_event_ids),
            tx.notes,
            tx.updated_at_ist,
        ]

    def _row_to_tx(self, r: list[Any]) -> StagedTransaction:
        r = r + [""] * (28 - len(r))
        return StagedTransaction(
            tx_id=str(r[0]),
            tx_datetime_ist=str(r[1]),
            indian_fy=str(r[2]),
            month_key=str(r[3]),
            merchant_canonical=str(r[4]),
            category=str(r[5]),
            amount_subtotal=_parse_float(r[6]),
            tax_amount=_parse_float(r[7]),
            optional_charge_amount=_parse_float(r[8]),
            amount_gross=_parse_float(r[9]),
            amount_net=_parse_float(r[10]),
            tx_type=TxType(str(r[11])) if r[11] else TxType.EXPENSE,
            payment_mode=PaymentMode(str(r[12])) if r[12] else None,
            account_id=str(r[13]) or None,
            payer=str(r[14]) or "shared",
            logged_by=str(r[15]) or "p1",
            order_or_bill_id=str(r[16]) or None,
            ticket_or_ref_nos=str(r[17]) or None,
            drive_file_url=str(r[18]),
            is_reimbursable=_parse_bool(r[19]),
            include_in_spend=_parse_bool(r[20]) if r[20] != "" else True,
            split_group_id=str(r[21]) or None,
            status=TxStatus(str(r[22])) if r[22] else TxStatus.PENDING_CLARIFICATION,
            clarification_reason=str(r[23]),
            is_locked_by_user=_parse_bool(r[24]),
            merged_raw_event_ids=_split_csv(r[25]),
            notes=str(r[26]),
            updated_at_ist=str(r[27]),
        )

    def list_staged_transactions(self) -> list[StagedTransaction]:
        now = time.monotonic()
        with self._staged_lock:
            if self._staged_cache and now < self._staged_cache[0]:
                return [tx.model_copy(deep=True) for tx in self._staged_cache[1]]
        rows = self._get_rows("'03_Staging_Reconciled'!A2:AB")
        parsed = [self._row_to_tx(r) for r in rows if r and r[0]]
        with self._staged_lock:
            self._staged_cache = (time.monotonic() + 30.0, parsed)
            return [tx.model_copy(deep=True) for tx in parsed]

    def get_staged_transaction(self, tx_id: str) -> StagedTransaction | None:
        row_num = self._find_row_number_by_id("03_Staging_Reconciled", tx_id)
        if row_num is None:
            return None
        rows = self._get_rows(f"'03_Staging_Reconciled'!A{row_num}:AB{row_num}")
        return self._row_to_tx(rows[0]) if rows else None

    def append_staged_transaction(self, tx: StagedTransaction) -> None:
        self._append_rows("'03_Staging_Reconciled'!A:AB", [self._tx_to_row(tx)])
        with self._staged_lock:
            self._staged_cache = None

    def append_staged_transactions_batch(self, txs: list[StagedTransaction]) -> None:
        if not txs:
            return
        self._append_rows("'03_Staging_Reconciled'!A:AB", [self._tx_to_row(t) for t in txs])
        with self._staged_lock:
            self._staged_cache = None

    def update_staged_transaction(
        self,
        tx: StagedTransaction,
        expected_updated_at_ist: str | None = None,
    ) -> None:
        row_num = self._find_row_number_by_id("03_Staging_Reconciled", tx.tx_id)
        if row_num is None:
            raise KeyError(f"Transaction {tx.tx_id} not found")
        if expected_updated_at_ist is not None:
            rows = self._get_rows(f"'03_Staging_Reconciled'!A{row_num}:AB{row_num}")
            current = self._row_to_tx(rows[0])
            if current.updated_at_ist != expected_updated_at_ist:
                raise ConflictError(
                    f"Stale updated_at_ist for {tx.tx_id}",
                    latest=current,
                )
        self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={
                    "valueInputOption": "USER_ENTERED",
                    "data": [
                        {
                            "range": f"'03_Staging_Reconciled'!A{row_num}:AB{row_num}",
                            "values": [self._tx_to_row(tx)],
                        }
                    ],
                },
            )
            .execute()
        )
        with self._staged_lock:
            self._staged_cache = None

    def update_staged_transactions_batch(self, txs: list[StagedTransaction]) -> int:
        if not txs:
            return 0
        col = self._get_rows("'03_Staging_Reconciled'!A2:A")
        row_map = {str(r[0]): idx for idx, r in enumerate(col, start=2) if r and r[0]}
        data: list[dict[str, Any]] = []
        for tx in txs:
            row_num = row_map.get(tx.tx_id)
            if row_num is None:
                continue
            data.append(
                {
                    "range": f"'03_Staging_Reconciled'!A{row_num}:AB{row_num}",
                    "values": [self._tx_to_row(tx)],
                }
            )
        if not data:
            return 0
        self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={"valueInputOption": "USER_ENTERED", "data": data},
            )
            .execute()
        )
        with self._staged_lock:
            self._staged_cache = None
        return len(data)

    def append_audit_log(self, entry: AuditLogEntry) -> None:
        self.append_audit_logs_batch([entry])

    def append_audit_logs_batch(self, entries: list[AuditLogEntry]) -> None:
        if not entries:
            return
        rows = [
            [
                e.log_id,
                e.timestamp_ist,
                e.component,
                e.action,
                e.raw_event_id,
                e.tx_id,
                e.gemini_tokens_in,
                e.gemini_tokens_out,
                e.est_cost_usd,
                e.dedup_outcome,
                e.status,
                e.details,
            ]
            for e in entries
        ]
        self._append_rows("'09_Audit_And_Sync_Log'!A:L", rows)

    def acquire_job_lock(self, lock_name: str, holder: str, ttl_seconds: int = 300) -> bool:
        lock_cell = "'09_Audit_And_Sync_Log'!N1:P1"
        rows = self._get_rows(lock_cell)
        now = time.time()
        if rows and len(rows[0]) >= 3:
            existing_name, existing_holder, expires_at = (
                str(rows[0][0]),
                str(rows[0][1]),
                _parse_float(rows[0][2], 0.0),
            )
            if existing_name == lock_name and existing_holder != holder and now < expires_at:
                return False
        self._exec_with_retry(
            lambda: self._sheets.spreadsheets()
            .values()
            .update(
                spreadsheetId=self.spreadsheet_id,
                range=lock_cell,
                valueInputOption="RAW",
                body={"values": [[lock_name, holder, str(now + ttl_seconds)]]},
            )
            .execute()
        )
        self.append_audit_log(
            AuditLogEntry(
                log_id=f"lock-{int(now)}",
                timestamp_ist=format_ist(),
                component=lock_name,
                action="LOCK_ACQUIRED",
                details=f"holder={holder}",
            )
        )
        return True

    def release_job_lock(self, lock_name: str, holder: str) -> None:
        lock_cell = "'09_Audit_And_Sync_Log'!N1:P1"
        rows = self._get_rows(lock_cell)
        if rows and len(rows[0]) >= 2 and str(rows[0][1]) == holder:
            self._exec_with_retry(
                lambda: self._sheets.spreadsheets()
                .values()
                .clear(
                    spreadsheetId=self.spreadsheet_id,
                    range=lock_cell,
                )
                .execute()
            )
