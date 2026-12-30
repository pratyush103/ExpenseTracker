"""Deterministic in-memory repository for hermetic tests and local development."""

from __future__ import annotations

import threading
import time

from app.models.schemas import (
    AccountRecord,
    AuditLogEntry,
    CategoryRecord,
    RawEventRecord,
    StagedTransaction,
    StoredExtractedItem,
)
from app.repositories import BaseExpenseRepository, ConflictError
from app.services.decision_classifier import is_propagatable_merchant, normalize_merchant_key


def default_accounts() -> list[AccountRecord]:
    return [
        AccountRecord(
            account_id="p1_cash",
            display_name="Cash",
            owner="p1",
            payment_mode="CASH",
            bank_or_issuer="CASH",
            match_tokens=["pratyush cash", "p1_cash"],
            priority_rank=10,
        ),
        AccountRecord(
            account_id="p2_cash",
            display_name="Cash",
            owner="p2",
            payment_mode="CASH",
            bank_or_issuer="CASH",
            match_tokens=["utkarsh cash", "p2_cash"],
            priority_rank=11,
        ),
        AccountRecord(
            account_id="p3_cash",
            display_name="Cash",
            owner="p3",
            payment_mode="CASH",
            bank_or_issuer="CASH",
            match_tokens=["dipashri cash", "p3_cash"],
            priority_rank=12,
        ),
        AccountRecord(
            account_id="shared_cash",
            display_name="Cash",
            owner="shared",
            payment_mode="CASH",
            bank_or_issuer="CASH",
            match_tokens=["petty cash", "office cash", "shared cash"],
            priority_rank=13,
        ),
        AccountRecord(
            account_id="fam_idfc_fastag_2cao",
            display_name="IDFC FIRST Business FASTag",
            owner="shared",
            payment_mode="FASTAG",
            bank_or_issuer="IDFC FIRST",
            last4="2CAO",
            dlt_senders=["IDFCFB", "IDFCFT", "VM-IDFCFB", "JD-IDFCFB"],
            match_tokens=["2cao", "2ca0", "mh16dp0872", "fastag"],
            priority_rank=5,
        ),
        AccountRecord(
            account_id="p1_hdfc_upi_1234",
            display_name="HDFC Business UPI",
            owner="p1",
            payment_mode="UPI",
            bank_or_issuer="HDFC",
            last4="1234",
            dlt_senders=["HDFCBK", "HDFCBN", "AD-HDFCBK"],
            match_tokens=["hdfc", "upi", "1234"],
            priority_rank=20,
        ),
        AccountRecord(
            account_id="p2_icici_cc_5678",
            display_name="ICICI Business Card",
            owner="p2",
            payment_mode="CREDIT_CARD",
            bank_or_issuer="ICICI",
            last4="5678",
            dlt_senders=["ICICIB", "ICICIT", "VK-ICICIB"],
            match_tokens=["icici", "5678", "credit card"],
            priority_rank=21,
        ),
        AccountRecord(
            account_id="p3_sbi_upi_9012",
            display_name="SBI Business UPI",
            owner="p3",
            payment_mode="UPI",
            bank_or_issuer="SBI",
            last4="9012",
            dlt_senders=["SBIBNK", "SBIUPI", "JX-SBIUPI"],
            match_tokens=["sbi", "9012", "upi"],
            priority_rank=22,
        ),
    ]


def default_categories() -> list[CategoryRecord]:
    return [
        CategoryRecord(
            category_id="transport",
            category_name="Transport / Cab / Toll / Metro",
            color_key="cat_blue",
            light_hex="#1E6091",
            dark_hex="#64B5F6",
            merchant_keywords=[
                "uber",
                "ola",
                "rapido",
                "fastag",
                "toll",
                "metro",
                "rail",
                "irctc",
                "fuel",
                "petrol",
                "diesel",
                "travel",
                "paytm travel",
                "redbus",
                "makemytrip",
                "goibibo",
                "yatra",
                "cleartrip",
                "indigo",
                "air india",
                "vistara",
                "akasa",
                "flight",
                "airlines",
                "bus",
                "train",
            ],
            default_gst_rate=0.05,
        ),
        CategoryRecord(
            category_id="dining",
            category_name="Dining & Food",
            color_key="cat_coral",
            light_hex="#C85A32",
            dark_hex="#FF8A65",
            merchant_keywords=[
                "royal china",
                "restaurant",
                "cafe",
                "zomato",
                "swiggy",
                "tea",
                "coffee",
                "catering",
                "caterer",
                "mcdonald",
                "taco bell",
                "sweets",
                "bakery",
                "fast food",
            ],
            default_gst_rate=0.05,
        ),
        CategoryRecord(
            category_id="groceries",
            category_name="Groceries & Essentials",
            color_key="cat_emerald",
            light_hex="#2D7D5F",
            dark_hex="#66BB9A",
            merchant_keywords=["dmart", "blinkit", "zepto", "bigbasket", "kirana"],
            default_gst_rate=0.05,
        ),
        CategoryRecord(
            category_id="utilities",
            category_name="Utilities & Bills",
            color_key="cat_indigo",
            light_hex="#4C56A8",
            dark_hex="#9FA8DA",
            merchant_keywords=["electricity", "airtel", "jio", "broadband", "gas", "water", "rent"],
            default_gst_rate=0.18,
        ),
        CategoryRecord(
            category_id="shopping",
            category_name="Shopping & Lifestyle",
            color_key="cat_plum",
            light_hex="#8E4585",
            dark_hex="#CE93D8",
            merchant_keywords=["amazon", "flipkart", "stationery", "supplies", "hardware"],
            default_gst_rate=0.18,
        ),
        CategoryRecord(
            category_id="health",
            category_name="Health & Pharmacy",
            color_key="cat_teal",
            light_hex="#00796B",
            dark_hex="#4DB6AC",
            merchant_keywords=["pharmacy", "apollo", "medplus", "clinic", "hospital"],
            default_gst_rate=0.12,
        ),
        CategoryRecord(
            category_id="lodging",
            category_name="Lodging",
            color_key="cat_ochre",
            light_hex="#B27A00",
            dark_hex="#FFD54F",
            merchant_keywords=[
                "hotel",
                "lodging",
                "marriott",
                "taj",
                "hyatt",
                "hilton",
                "radisson",
                "oyo",
                "airbnb",
                "resort",
                "homestay",
                "hostel",
                "guest house",
                "inn",
                "stay",
            ],
            default_gst_rate=0.12,
        ),
        CategoryRecord(
            category_id="misc",
            category_name="Misc / Uncategorized",
            color_key="cat_slate",
            light_hex="#5C6B73",
            dark_hex="#B0BEC5",
            merchant_keywords=[],
            default_gst_rate=0.0,
        ),
    ]


class InMemoryExpenseRepository(BaseExpenseRepository):
    def __init__(
        self,
        accounts: list[AccountRecord] | None = None,
        categories: list[CategoryRecord] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.accounts = list(accounts) if accounts is not None else default_accounts()
        self.categories = list(categories) if categories is not None else default_categories()
        self.raw_events: dict[str, RawEventRecord] = {}
        self.extracted_items: list[StoredExtractedItem] = []
        self.staged: dict[str, StagedTransaction] = {}
        self.audit_logs: list[AuditLogEntry] = []
        self._job_locks: dict[str, tuple[str, float]] = {}

    def get_accounts(self) -> list[AccountRecord]:
        with self._lock:
            return [a.model_copy(deep=True) for a in self.accounts if a.is_active]

    def append_account(self, account: AccountRecord) -> AccountRecord:
        added = self.append_accounts_batch([account])
        if added:
            return added[0]
        with self._lock:
            for a in self.accounts:
                if a.account_id == account.account_id:
                    return a.model_copy(deep=True)
        return account.model_copy(deep=True)

    def append_accounts_batch(self, accounts: list[AccountRecord]) -> list[AccountRecord]:
        if not accounts:
            return []
        added: list[AccountRecord] = []
        with self._lock:
            existing_ids = {a.account_id for a in self.accounts}
            for acc in accounts:
                if acc.account_id not in existing_ids:
                    copy = acc.model_copy(deep=True)
                    self.accounts.append(copy)
                    existing_ids.add(acc.account_id)
                    added.append(copy)
        return added

    def get_categories(self) -> list[CategoryRecord]:
        with self._lock:
            return [c.model_copy(deep=True) for c in self.categories]

    def upsert_merchant_category_rule(self, merchant_key: str, category_name: str) -> bool:
        key = normalize_merchant_key(merchant_key)
        if not is_propagatable_merchant(key):
            return False
        target_name = category_name.strip().lower()
        with self._lock:
            target_cat = next(
                (c for c in self.categories if c.category_name.strip().lower() == target_name),
                None,
            )
            if target_cat is None:
                return False
            for cat in self.categories:
                if cat.category_id == target_cat.category_id:
                    if not any(normalize_merchant_key(kw) == key for kw in cat.merchant_keywords):
                        cat.merchant_keywords.append(key)
                else:
                    cat.merchant_keywords = [
                        kw for kw in cat.merchant_keywords if normalize_merchant_key(kw) != key
                    ]
            return True

    def find_raw_event_by_hash(self, payload_sha256: str) -> RawEventRecord | None:
        with self._lock:
            for ev in self.raw_events.values():
                if ev.payload_sha256 == payload_sha256:
                    return ev.model_copy(deep=True)
            return None

    def append_raw_event(self, event: RawEventRecord) -> None:
        with self._lock:
            self.raw_events[event.raw_event_id] = event.model_copy(deep=True)

    def append_raw_events_batch(self, events: list[RawEventRecord]) -> None:
        with self._lock:
            for event in events:
                self.raw_events[event.raw_event_id] = event.model_copy(deep=True)

    def update_raw_event(self, event: RawEventRecord) -> None:
        with self._lock:
            self.raw_events[event.raw_event_id] = event.model_copy(deep=True)

    def list_raw_events(self) -> list[RawEventRecord]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self.raw_events.values()]

    def delete_raw_events_before(self, cutoff_iso: str) -> int:
        with self._lock:
            to_delete = [
                eid for eid, ev in self.raw_events.items() if ev.received_at_ist < cutoff_iso
            ]
            for eid in to_delete:
                del self.raw_events[eid]
            return len(to_delete)

    def append_extracted_items(self, items: list[StoredExtractedItem]) -> None:
        with self._lock:
            self.extracted_items.extend(i.model_copy(deep=True) for i in items)

    def list_staged_transactions(self) -> list[StagedTransaction]:
        with self._lock:
            return [tx.model_copy(deep=True) for tx in self.staged.values()]

    def get_staged_transaction(self, tx_id: str) -> StagedTransaction | None:
        with self._lock:
            tx = self.staged.get(tx_id)
            return tx.model_copy(deep=True) if tx else None

    def append_staged_transaction(self, tx: StagedTransaction) -> None:
        with self._lock:
            self.staged[tx.tx_id] = tx.model_copy(deep=True)

    def append_staged_transactions_batch(self, txs: list[StagedTransaction]) -> None:
        with self._lock:
            for tx in txs:
                self.staged[tx.tx_id] = tx.model_copy(deep=True)

    def update_staged_transaction(
        self,
        tx: StagedTransaction,
        expected_updated_at_ist: str | None = None,
    ) -> None:
        with self._lock:
            current = self.staged.get(tx.tx_id)
            if current is None:
                raise KeyError(f"Transaction {tx.tx_id} not found")
            if expected_updated_at_ist is not None and (
                current.updated_at_ist != expected_updated_at_ist
            ):
                raise ConflictError(
                    f"Stale updated_at_ist for {tx.tx_id}: "
                    f"expected {expected_updated_at_ist}, got {current.updated_at_ist}",
                    latest=current.model_copy(deep=True),
                )
            self.staged[tx.tx_id] = tx.model_copy(deep=True)

    def update_staged_transactions_batch(self, txs: list[StagedTransaction]) -> int:
        if not txs:
            return 0
        updated = 0
        with self._lock:
            for tx in txs:
                if tx.tx_id in self.staged:
                    self.staged[tx.tx_id] = tx.model_copy(deep=True)
                    updated += 1
        return updated

    def append_audit_log(self, entry: AuditLogEntry) -> None:
        with self._lock:
            self.audit_logs.append(entry.model_copy(deep=True))

    def append_audit_logs_batch(self, entries: list[AuditLogEntry]) -> None:
        with self._lock:
            self.audit_logs.extend(e.model_copy(deep=True) for e in entries)

    def acquire_job_lock(self, lock_name: str, holder: str, ttl_seconds: int = 300) -> bool:
        with self._lock:
            now = time.monotonic()
            existing = self._job_locks.get(lock_name)
            if existing is not None:
                owner, expires_at = existing
                if owner != holder and now < expires_at:
                    return False
            self._job_locks[lock_name] = (holder, now + ttl_seconds)
            return True

    def release_job_lock(self, lock_name: str, holder: str) -> None:
        with self._lock:
            existing = self._job_locks.get(lock_name)
            if existing is not None and existing[0] == holder:
                del self._job_locks[lock_name]
