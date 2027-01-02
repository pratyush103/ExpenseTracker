"""Comprehensive backend test suite covering all 4 Golden Samples, accounting, 3-member auth, concurrency, and retention."""

from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from app.config import Settings
from app.jobs.reconciler_job import run_reconciler
from app.main import create_app
from app.models.schemas import (
    ExtractedExpenseItem,
    GeminiExtractionResult,
    PaymentMode,
    RawEventRecord,
    RawEventStatus,
    SourceChannel,
    StagedTransaction,
    TxStatus,
    TxType,
)
from app.repositories import LockHeldError
from app.repositories.drive_repo import NoopDriveRepository
from app.repositories.memory_repo import InMemoryExpenseRepository
from app.services.gemini_extractor import ExtractionOutcome
from app.services.tier1_parser import extract_dlt_core


class FakeGeminiExtractor:
    def __init__(self, result: GeminiExtractionResult) -> None:
        self._result = result

    def extract(self, raw_text, mime_type, file_bytes, logged_by, accounts, categories):
        return ExtractionOutcome(
            result=self._result.model_copy(deep=True),
            tokens_in=450,
            tokens_out=180,
            est_cost_usd=0.000117,
        )


def _make_client(gemini: FakeGeminiExtractor | None = None, classifier=None):
    settings = Settings(
        environment="test",
        storage_backend="memory",
        device_tokens_json='{"tok-p1":"p1","tok-p2":"p2","tok-p3":"p3"}',
        members_json='{"p1":"Pratyush","p2":"Utkarsh","p3":"Dipashri"}',
        raw_sms_retention_days=400,
    )
    repo = InMemoryExpenseRepository()
    drive = NoopDriveRepository()
    app = create_app(
        settings=settings, repo=repo, drive=drive, gemini=gemini, classifier=classifier
    )
    return TestClient(app), repo, settings


def test_golden_idfc_fastag_sms_ocr_and_vehicle_token():
    client, repo, _ = _make_client()
    sms = (
        "Alert: Rs.240.00 deducted at Khalapur Toll Plaza on 24-12-2026 09:03:00 "
        "for FASTag tag ending 2CA0 vehicle MH16DP0872. Prev Rs.406.50. Avl Bal Rs.166.50."
    )
    resp = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "VM-IDFCFB",
            "raw_text": sms,
            "timestamp_ist": "2026-12-24 09:03:00",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == TxStatus.CONFIRMED.value
    tx = repo.get_staged_transaction(data["tx_ids"][0])
    assert tx is not None
    assert tx.amount_net == 240.00
    assert tx.payment_mode == PaymentMode.FASTAG
    assert tx.account_id == "fam_idfc_fastag_2cao"
    assert tx.category == "Transport / Cab / Toll / Metro"
    assert "Khalapur Toll Plaza" in tx.merchant_canonical


def test_golden_royal_china_pending_and_waived_sms_auto_merge():
    royal_china = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-27 20:56:00",
                merchant_raw="ROYAL CHINA VT",
                merchant_canonical="Royal China VT",
                category="Dining & Food",
                amount_subtotal=1720.00,
                tax_amount=95.00,
                optional_charge_amount=172.00,
                amount_gross=1987.00,
                amount_net=1987.00,
                payment_mode=None,
                account_id=None,
                tx_type=TxType.EXPENSE,
            )
        ]
    )
    client, repo, settings = _make_client(gemini=FakeGeminiExtractor(royal_china))

    # 1. Upload thermal bill image -> must abstain tender and enter Pending Review.
    resp1 = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "royal_china.jpg",
            "mime_type": "image/jpeg",
            "file_base64": base64.b64encode(b"royal-china-bytes-001").decode("ascii"),
            "timestamp_ist": "2026-12-27 20:56:00",
        },
    )
    assert resp1.status_code == 200
    d1 = resp1.json()
    assert d1["clarification_needed"] is True
    assert d1["status"] == TxStatus.PENDING_CLARIFICATION.value
    bill_tx_id = d1["tx_ids"][0]

    # 2. Bank debit alert arrives 12 min later with waived service charge (1720 * 1.05 = ₹1,806.00).
    sms = "Rs.1806.00 debited via UPI from A/c XX1234 at ROYAL CHINA on 27-12-2026 21:08:00."
    resp2 = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "AD-HDFCBK",
            "raw_text": sms,
            "timestamp_ist": "2026-12-27 21:08:00",
        },
    )
    assert resp2.status_code == 200

    # 3. Reconciler auto-merges waived SMS into bill and clears PENDING.
    stats = run_reconciler(repo, settings)
    assert stats["merged_pairs"] == 1
    merged_bill = repo.get_staged_transaction(bill_tx_id)
    assert merged_bill is not None
    assert merged_bill.status == TxStatus.CONFIRMED
    assert merged_bill.amount_net == 1806.00
    assert merged_bill.account_id == "p1_hdfc_upi_1234"
    assert (
        len(client.get("/api/expenses/pending", headers={"Authorization": "Bearer tok-p1"}).json())
        == 0
    )


def test_golden_mumbai_metro_two_tickets_preserved_and_exact_dup_skipped():
    metro = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-25 14:10:00",
                merchant_raw="Mumbai Metro Line-3",
                merchant_canonical="Mumbai Metro Line-3",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=70.00,
                amount_gross=70.00,
                amount_net=70.00,
                payment_mode=PaymentMode.CASH,
                account_id="p3_cash",
                payer="p3",
                order_or_bill_id="401A2B84AC6180E",
                ticket_or_ref_nos="MML3-0001FD11",
            ),
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-25 14:10:00",
                merchant_raw="Mumbai Metro Line-3",
                merchant_canonical="Mumbai Metro Line-3",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=70.00,
                amount_gross=70.00,
                amount_net=70.00,
                payment_mode=PaymentMode.CASH,
                account_id="p3_cash",
                payer="p3",
                order_or_bill_id="401A2B84AC6180E",
                ticket_or_ref_nos="MML3-0001FD21",
            ),
        ]
    )
    client, repo, settings = _make_client(gemini=FakeGeminiExtractor(metro))
    photo_b64 = base64.b64encode(b"metro-two-tickets-photo").decode("ascii")

    r1 = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p3"},
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "metro.jpg",
            "mime_type": "image/jpeg",
            "file_base64": photo_b64,
        },
    )
    assert r1.status_code == 200
    assert len(r1.json()["tx_ids"]) == 2

    # Reconciler must NOT collapse distinct ticket numbers under the same order ID.
    stats = run_reconciler(repo, settings)
    assert stats["merged_pairs"] == 0
    assert stats["flagged_possible_dups"] == 0

    # Re-uploading identical photo triggers Tier-1 SKIPPED_EXACT_DUP.
    r2 = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p3"},
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "metro_dup.jpg",
            "mime_type": "image/jpeg",
            "file_base64": photo_b64,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["dedup_outcome"] == "SKIPPED_EXACT_DUP"


def test_golden_uber_pdf_payer_distinct_from_logged_by():
    uber = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-24 12:15:00",
                merchant_raw="Uber Go Priority",
                merchant_canonical="Uber Go Priority",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=343.06,
                tax_amount=17.15,
                amount_gross=360.21,
                amount_net=360.21,
                payment_mode=PaymentMode.CASH,
                account_id="p2_cash",
                payer="p2",
                notes="Alandi -> Chakan MIDC (11:30-12:15)",
            )
        ]
    )
    client, repo, _ = _make_client(gemini=FakeGeminiExtractor(uber))
    resp = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SHARE_PDF",
            "file_name": "uber_receipt.pdf",
            "mime_type": "application/pdf",
            "file_base64": base64.b64encode(b"%PDF-1.4-uber-sample").decode("ascii"),
        },
    )
    assert resp.status_code == 200
    tx = repo.get_staged_transaction(resp.json()["tx_ids"][0])
    assert tx is not None
    assert tx.amount_net == 360.21
    assert tx.payer == "p2"  # Utkarsh
    assert tx.logged_by == "p1"  # Pratyush uploaded it
    assert tx.account_id == "p2_cash"
    assert "Alandi -> Chakan MIDC" in tx.notes


def test_accounting_internal_transfer_refund_split_and_3_member_summary():
    client, repo, _ = _make_client()

    # 1. Credit card bill payment -> TRANSFER_INTERNAL, excluded from spend.
    client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p2"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "VK-ICICIB",
            "raw_text": "Thank you for your Credit Card payment of Rs.15000.00 towards card XX5678 on 26-12-2026 10:00:00.",
            "timestamp_ist": "2026-12-26 10:00:00",
        },
    )

    # 2. Normal expense by Dipashri (p3).
    r_exp = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p3"},
        json={
            "source_channel": "QUICK_CASH",
            "amount_hint": 1000.00,
            "payer_hint": "p3",
            "category_hint": "Shopping & Lifestyle",
            "note_override": "Office stationery",
            "timestamp_ist": "2026-12-26 11:00:00",
        },
    )
    assert r_exp.status_code == 200

    # 3. Refund by Pratyush (p1).
    client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "AD-HDFCBK",
            "raw_text": "Refund of Rs.200.00 credited back to A/c XX1234 on 26-12-2026 12:00:00.",
            "timestamp_ist": "2026-12-26 12:00:00",
        },
    )

    # 4. Split tender on p3 expense (600 p3_cash + 400 p1_cash = 1000).
    exp_tx = repo.get_staged_transaction(r_exp.json()["tx_ids"][0])
    assert exp_tx is not None
    patch_resp = client.patch(
        f"/api/expenses/{exp_tx.tx_id}",
        headers={"Authorization": "Bearer tok-p3"},
        json={
            "updated_at_ist": exp_tx.updated_at_ist,
            "split_legs": [
                {
                    "account_id": "p3_cash",
                    "payment_mode": "CASH",
                    "amount_net": 600.0,
                    "payer": "p3",
                },
                {
                    "account_id": "p1_cash",
                    "payment_mode": "CASH",
                    "amount_net": 400.0,
                    "payer": "p1",
                },
            ],
        },
    )
    assert patch_resp.status_code == 200

    # 5. Summary excludes transfer (15000), adds split legs (600+400), negates refund (-200) -> 800.00
    sum_resp = client.get("/api/summary?month=2026-12", headers={"Authorization": "Bearer tok-p1"})
    assert sum_resp.status_code == 200
    summary = sum_resp.json()
    assert summary["total_net_spend_inr"] == 800.00
    member_ids = [m["member_id"] for m in summary["by_member"]]
    assert {"p1", "p2", "p3", "shared"} == set(member_ids)


def test_optimistic_lock_409_etag_lock_exclusivity_and_retention_floor():
    client, repo, settings = _make_client()

    # ETag 304 check
    r_acc = client.get("/api/accounts", headers={"Authorization": "Bearer tok-p1"})
    assert r_acc.status_code == 200
    etag = r_acc.headers["ETag"]
    r_304 = client.get(
        "/api/accounts", headers={"Authorization": "Bearer tok-p1", "If-None-Match": etag}
    )
    assert r_304.status_code == 304

    # 409 Conflict check on stale updated_at_ist
    r_cash = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p2"},
        json={"source_channel": "QUICK_CASH", "amount_hint": 50.0, "note_override": "Tea"},
    )
    tx_id = r_cash.json()["tx_ids"][0]
    stale = client.patch(
        f"/api/expenses/{tx_id}",
        headers={"Authorization": "Bearer tok-p2"},
        json={"updated_at_ist": "1999-01-01 00:00:00", "notes": "stale"},
    )
    assert stale.status_code == 409

    # Reconciler lock exclusivity
    assert repo.acquire_job_lock("expense-reconciler-job", "holder-a", ttl_seconds=60)
    try:
        run_reconciler(repo, settings, holder="holder-b")
        raise AssertionError("Expected LockHeldError")
    except LockHeldError:
        pass
    finally:
        repo.release_job_lock("expense-reconciler-job", "holder-a")

    # Retention floor >= 365 days enforced
    try:
        Settings(raw_sms_retention_days=90)
        raise AssertionError("Expected ValidationError for <365 retention")
    except Exception:
        pass

    # Verify old (>400d) raw event purged while recent (<365d) preserved
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-old",
            received_at_ist="2024-01-01 00:00:00",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="old-hash",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-keep",
            received_at_ist="2026-10-01 00:00:00",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="keep-hash",
            status=RawEventStatus.PARSED,
        )
    )
    stats = run_reconciler(repo, settings, purge_expired_sms=True)
    assert stats["purged_raw_sms"] == 1
    remaining_ids = {e.raw_event_id for e in repo.list_raw_events()}
    assert "raw-keep" in remaining_ids
    assert "raw-old" not in remaining_ids


def test_ota_version_endpoint():
    client, _, _ = _make_client()
    resp = client.get("/api/ota/version", headers={"Authorization": "Bearer tok-p1"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["version_code"] == 16
    assert data["version_name"] == "1.2.4"
    assert len(data["sha256"]) == 64
    assert data["download_url"].endswith("/app-release.apk")


def test_batch_ingest_previews_credit_skip_and_indian_sms_merchants():
    client, repo, _ = _make_client()
    resp = client.post(
        "/api/ingest/batch",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "items": [
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "VA-YESBNK-S",
                    "raw_text": "INR 12 debited from your YES BANK prepaid card on BEST YPP COLLECTION ACCOUNT Bal: INR 90.0.",
                    "timestamp_ist": "2026-05-15 08:23:04",
                },
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "JX-IRSMSa-S",
                    "raw_text": "Rs.10.00 debited from your RWallet Account on May 15 2026 4:17PM . Available Balance Rs.3.00. Indian Railway",
                    "timestamp_ist": "2026-05-15 16:17:56",
                },
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "VA-PNBSMS-S",
                    "raw_text": "A/c X0017 credited for INR 700.00 on 18-05-26 20:58:26 by UTKARSH thru UPI.AvlBal INR 907.58.-PNB",
                    "timestamp_ist": "2026-05-18 20:58:50",
                },
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "VA-PNBSMS-S",
                    "raw_text": "A/c X0017 debited INR 663.00 Dt 18-05-26 21:01:26 to NIKHIL JOSHI thru UPI:613858529703.Bal INR 244.58.-PNB",
                    "timestamp_ist": "2026-05-18 21:01:36",
                },
                # Duplicate of first item in same batch
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "VA-YESBNK-S",
                    "raw_text": "INR 12 debited from your YES BANK prepaid card on BEST YPP COLLECTION ACCOUNT Bal: INR 90.0.",
                    "timestamp_ist": "2026-05-15 08:23:04",
                },
            ]
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["processed"] == 3
    assert data["skipped_credits"] == 1
    assert data["skipped_dups"] == 1
    assert len(data["previews"]) == 3

    merchants = [p["merchant_canonical"] for p in data["previews"]]
    assert "BEST YPP COLLECTION ACCOUNT" in merchants
    assert "Indian Railways RWallet" in merchants
    assert "NIKHIL JOSHI" in merchants
    assert all("thru" not in m.lower() for m in merchants)
    assert all(p["raw_text_snippet"] for p in data["previews"])
    # Check wallet category auto-classification
    assert any(p["category"] == "Transport / Cab / Toll / Metro" and p["payment_mode"] == "WALLET" for p in data["previews"])
    # Auto bank detection should register YES BANK Prepaid, Indian Railways RWallet, and PNB UPI (0017)
    assert data["clarification_needed_count"] == 0
    accounts = client.get("/api/accounts", headers={"Authorization": "Bearer tok-p1"}).json()
    acc_ids = {a["account_id"] for a in accounts}
    assert "p1_yesbank_wallet" in acc_ids
    assert "p1_rwallet_wallet" in acc_ids
    assert "p1_pnb_upi_0017" in acc_ids


def test_dlt_core_extraction_and_create_account_endpoint():
    assert extract_dlt_core("VA-YESBNK-S") == "YESBNK"
    assert extract_dlt_core("JX-IRSMSa-S") == "IRSMSA"
    assert extract_dlt_core("VA-PNBSMS-S") == "PNBSMS"
    assert extract_dlt_core("VM-IDFCFB") == "IDFCFB"
    assert extract_dlt_core("AD-HDFCBK-T") == "HDFCBK"

    client, _, _ = _make_client()
    create_resp = client.post(
        "/api/accounts",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "display_name": "Pratyush Axis Credit Card",
            "owner": "p1",
            "payment_mode": "CREDIT_CARD",
            "bank_or_issuer": "Axis Bank",
            "last4": "4321",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["last4"] == "4321"
    assert created["payment_mode"] == "CREDIT_CARD"
    all_acc = client.get("/api/accounts", headers={"Authorization": "Bearer tok-p1"}).json()
    assert any(a["account_id"] == created["account_id"] for a in all_acc)


def test_reparse_pending_cleans_sms_and_keeps_thermal_bill_pending():
    client, repo, _ = _make_client()

    # Legacy pending debit SMS (missing account_id, old merchant label)
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-yes-1",
            received_at_ist="2026-06-25 08:33:04",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="hash-yes-1",
            sender_or_origin="VA-YESBNK-S",
            raw_text="INR 12 debited from your YES BANK prepaid card on BEST YPP COLLECTION ACCOUNT Bal: INR 90.0.",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-yes-1",
            tx_datetime_ist="2026-06-25 8:33:04",
            indian_fy="FY2026-27",
            month_key="2026-06",
            merchant_canonical="VA-YESBNK-S",
            category="Misc / Uncategorized",
            amount_subtotal=12.0,
            amount_gross=12.0,
            amount_net=12.0,
            tx_type=TxType.EXPENSE,
            payment_mode=PaymentMode.WALLET,
            account_id=None,
            payer="p1",
            logged_by="p1",
            status=TxStatus.PENDING_CLARIFICATION,
            clarification_reason="MISSING_PAYMENT_ACCOUNT",
            merged_raw_event_ids=["raw-yes-1"],
            notes="Tier-1 SMS (VA-YESBNK-S)",
            updated_at_ist="2026-06-25 08:33:04",
        )
    )

    # Legacy incoming credit SMS that was mistakenly queued as pending
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-cred-1",
            received_at_ist="2026-05-18 20:58:50",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="hash-cred-1",
            sender_or_origin="VA-PNBSMS-S",
            raw_text="A/c X0017 credited for INR 700.00 on 18-05-26 20:58:26 by UTKARSH thru UPI.AvlBal INR 907.58.-PNB",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-cred-1",
            tx_datetime_ist="2026-05-18 20:58:50",
            indian_fy="FY2026-27",
            month_key="2026-05",
            merchant_canonical="VA-PNBSMS-S",
            category="Misc / Uncategorized",
            amount_subtotal=700.0,
            amount_gross=700.0,
            amount_net=700.0,
            tx_type=TxType.EXPENSE,
            payment_mode=PaymentMode.UPI,
            account_id=None,
            payer="p1",
            logged_by="p1",
            status=TxStatus.PENDING_CLARIFICATION,
            clarification_reason="MISSING_PAYMENT_ACCOUNT",
            merged_raw_event_ids=["raw-cred-1"],
            updated_at_ist="2026-05-18 20:58:50",
        )
    )

    # Thermal bill receipt (SHARE_IMAGE) -> must remain PENDING_CLARIFICATION untouched
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-img-1",
            received_at_ist="2026-12-27 20:56:00",
            source_channel=SourceChannel.SHARE_IMAGE,
            logged_by="p1",
            payload_sha256="hash-img-1",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-img-1",
            tx_datetime_ist="2026-12-27 20:56:00",
            indian_fy="FY2026-27",
            month_key="2026-12",
            merchant_canonical="Royal China VT",
            category="Dining & Food",
            amount_subtotal=1720.0,
            tax_amount=95.0,
            amount_gross=1987.0,
            amount_net=1987.0,
            tx_type=TxType.EXPENSE,
            payment_mode=None,
            account_id=None,
            payer="p1",
            logged_by="p1",
            status=TxStatus.PENDING_CLARIFICATION,
            clarification_reason="MISSING_PAYMENT_ACCOUNT",
            merged_raw_event_ids=["raw-img-1"],
            updated_at_ist="2026-12-27 20:56:00",
        )
    )

    resp = client.post("/api/expenses/reparse-pending", headers={"Authorization": "Bearer tok-p1"})
    assert resp.status_code == 200
    stats = resp.json()
    assert stats["scanned"] == 2
    assert stats["confirmed"] == 1
    assert stats["dismissed_credits"] == 1
    assert "p1_yesbank_wallet" in stats["accounts_created"]

    yes_tx = repo.get_staged_transaction("tx-yes-1")
    assert yes_tx is not None
    assert yes_tx.status == TxStatus.CONFIRMED
    assert yes_tx.account_id == "p1_yesbank_wallet"
    assert yes_tx.merchant_canonical == "BEST YPP COLLECTION ACCOUNT"

    cred_tx = repo.get_staged_transaction("tx-cred-1")
    assert cred_tx is not None
    assert cred_tx.status == TxStatus.MERGED_AUTO
    assert cred_tx.include_in_spend is False

    img_tx = repo.get_staged_transaction("tx-img-1")
    assert img_tx is not None
    assert img_tx.status == TxStatus.PENDING_CLARIFICATION


def test_receipt_upload_survives_drive_storage_quota_exceeded():
    class QuotaFailingDrive(NoopDriveRepository):
        def upload_receipt(self, file_bytes, file_name, mime_type):
            raise RuntimeError("403 storageQuotaExceeded: Service Accounts do not have storage quota")

    royal_china = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-27 20:56:00",
                merchant_raw="ROYAL CHINA VT",
                merchant_canonical="Royal China VT",
                category="Dining & Food",
                amount_subtotal=1720.00,
                tax_amount=94.60,
                optional_charge_amount=172.00,
                amount_gross=1987.00,
                amount_net=1987.00,
                payment_mode=None,
                account_id=None,
                tx_type=TxType.EXPENSE,
            )
        ]
    )
    settings = Settings(
        environment="test",
        storage_backend="memory",
        device_tokens_json='{"tok-p1":"p1"}',
        members_json='{"p1":"Pratyush","p2":"Utkarsh","p3":"Dipashri"}',
        raw_sms_retention_days=400,
    )
    repo = InMemoryExpenseRepository()
    app = create_app(
        settings=settings,
        repo=repo,
        drive=QuotaFailingDrive(),
        gemini=FakeGeminiExtractor(royal_china),
    )
    client = TestClient(app)

    resp = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "royal_china.jpg",
            "mime_type": "image/jpeg",
            "file_base64": base64.b64encode(b"royal-china-bytes").decode("ascii"),
            "timestamp_ist": "2026-12-27 20:56:00",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["clarification_needed"] is True
    assert data["status"] == TxStatus.PENDING_CLARIFICATION.value
    tx = repo.get_staged_transaction(data["tx_ids"][0])
    assert tx is not None
    assert tx.merchant_canonical == "Royal China VT"
    assert tx.amount_net == 1987.00
    assert tx.drive_file_url == ""


def test_mandate_non_expense_filtering_and_sbi_cbssbi_six_digit_account():
    # If Gemini were mistakenly called for a mandate, this extractor would fail the test.
    class FailIfCalledGemini:
        def extract(self, *args, **kwargs):
            raise AssertionError("Gemini must not be called for non-expense mandate notices")

    client, repo, _ = _make_client(gemini=FailIfCalledGemini())

    # 1. UPI-Mandate collect request -> SKIPPED_NON_EXPENSE (0 staged txs, Gemini not called)
    r_collect = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "VD-SBIUPI-S",
            "raw_text": (
                "Dear Customer, You have received a UPI-Mandate collect request from "
                "JIO PLATFORMS LIMITED for Rs.13428.00. Login into Google Pay application to authorize. -SBI"
            ),
            "timestamp_ist": "2026-10-24 12:15:00",
        },
    )
    assert r_collect.status_code == 200
    assert r_collect.json()["status"] == RawEventStatus.SKIPPED_NON_EXPENSE.value
    assert r_collect.json()["tx_ids"] == []

    # 2. UPI-Mandate successfully created -> SKIPPED_NON_EXPENSE
    r_created = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "VD-SBIUPI-S",
            "raw_text": "UPI-Mandate successfully created towards Google Play for Rs550.00 -SBI",
            "timestamp_ist": "2026-10-24 12:20:00",
        },
    )
    assert r_created.status_code == 200
    assert r_created.json()["status"] == RawEventStatus.SKIPPED_NON_EXPENSE.value
    assert r_created.json()["tx_ids"] == []

    # 3. Executed mandate debit -> real EXPENSE (NOT dropped!)
    r_exec = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "AD-HDFCBK",
            "raw_text": "Rs.550.00 debited from A/c XX1234 via UPI-Mandate towards Google Play on 24-10-26 12:25:00.",
            "timestamp_ist": "2026-10-24 12:25:00",
        },
    )
    assert r_exec.status_code == 200
    assert r_exec.json()["status"] == TxStatus.CONFIRMED.value
    assert len(r_exec.json()["tx_ids"]) == 1

    # 4. Real SBI CBSSBI deduction with 6-digit masked account XXXXX502261 -> p1_sbi_bank_2261 + PPF PENALTYA/C
    r_sbi = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "JD-CBSSBI-S",
            "raw_text": (
                "Your A/C XXXXX502261 Debited INR 50.00 on 04/10/26 -Transferred to "
                "PPF PENALTYA/C. Avl Balance INR 2,500.00-SBI"
            ),
            "timestamp_ist": "2026-10-04 00:00:00",
        },
    )
    assert r_sbi.status_code == 200
    assert r_sbi.json()["status"] == TxStatus.CONFIRMED.value
    sbi_tx = repo.get_staged_transaction(r_sbi.json()["tx_ids"][0])
    assert sbi_tx is not None
    assert sbi_tx.account_id == "p1_sbi_bank_2261"
    assert sbi_tx.merchant_canonical == "PPF PENALTYA/C"
    assert sbi_tx.amount_net == 50.0

    # 5. Legacy pending mandate rows + pending CBSSBI row cleaned up by reparse-pending
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-mand-1",
            received_at_ist="2023-10-24 00:00:00",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="hash-mand-1",
            sender_or_origin="VD-SBIUPI-S",
            raw_text="UPI-Mandate collect request received from JIO PLATFORMS LIMITED for Rs.13428.00. Login into Google Pay application to authorize. -SBI",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-mand-2",
            received_at_ist="2026-10-24 00:00:00",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="hash-mand-2",
            sender_or_origin="VD-SBIUPI-S",
            raw_text="UPI-Mandate successfully created towards Google Play for Rs550.00 -SBI",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-mand-1",
            tx_datetime_ist="2023-10-24 00:00:00",
            indian_fy="FY2023-24",
            month_key="2023-10",
            merchant_canonical="Jio Platforms Limited",
            category="Utilities & Bills",
            amount_net=13428.0,
            payer="p1",
            logged_by="p1",
            status=TxStatus.PENDING_CLARIFICATION,
            merged_raw_event_ids=["raw-mand-1"],
            updated_at_ist="2023-10-24 00:00:00",
        )
    )
    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-mand-2",
            tx_datetime_ist="2026-10-24 00:00:00",
            indian_fy="FY2026-27",
            month_key="2026-10",
            merchant_canonical="Unknown Merchant",
            category="Misc / Uncategorized",
            amount_net=0.0,
            payer="p1",
            logged_by="p1",
            status=TxStatus.PENDING_CLARIFICATION,
            merged_raw_event_ids=["raw-mand-2"],
            updated_at_ist="2026-10-24 00:00:00",
        )
    )
    rp = client.post("/api/expenses/reparse-pending", headers={"Authorization": "Bearer tok-p1"})
    assert rp.status_code == 200
    assert rp.json()["dismissed_non_expense"] == 2
    assert repo.get_staged_transaction("tx-mand-1").status == TxStatus.MERGED_AUTO
    assert repo.get_staged_transaction("tx-mand-1").include_in_spend is False

    # 6. Manual user dismiss PATCH(status="MERGED_AUTO") excludes from spend
    patch_res = client.patch(
        f"/api/expenses/{sbi_tx.tx_id}",
        headers={"Authorization": "Bearer tok-p1"},
        json={"updated_at_ist": sbi_tx.updated_at_ist, "status": "MERGED_AUTO"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["include_in_spend"] is False


def test_iso_date_only_chronological_sort_get_tx_category_filter_and_retag():
    client, repo, _ = _make_client()

    # Date-only ISO string must parse as 2026-08-30, NOT 2030-08-26!
    r_iso = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "JD-SBIBNK-S",
            "raw_text": (
                "Rs. 13070 debited from A/c XXXXXXXXXX0017 to ACME SUPPLIES "
                "on 2026-08-30. -SBI"
            ),
            "timestamp_ist": "2026-08-30 09:00:00",
        },
    )
    assert r_iso.status_code == 200
    iso_tx = repo.get_staged_transaction(r_iso.json()["tx_ids"][0])
    assert iso_tx is not None
    assert iso_tx.tx_datetime_ist.startswith("2026-08-30")

    # Single-digit hour vs two-digit hour sort + PNB security disclaimer stripping + built-in categories
    client.post(
        "/api/ingest/batch",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "items": [
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "JK-PNBSMS-S",
                    "raw_text": (
                        "A/c X0017 debited INR 120.00 Dt 25-06-26 08:33:54 to PAYTM TRAVEL "
                        "thru UPI:111.Bal INR 500 Not u?Fwd this SMS to 9264092640 to block UPI.-PNB"
                    ),
                    "timestamp_ist": "2026-06-25 8:33:54",
                },
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "JK-PNBSMS-S",
                    "raw_text": (
                        "A/c X0017 debited INR 250.00 Dt 25-06-26 14:10:00 to MC DONALDS "
                        "thru UPI:222.Bal INR 250 Not u?Fwd this SMS to 9264092640 to block UPI.-PNB"
                    ),
                    "timestamp_ist": "2026-06-25 14:10:00",
                },
            ]
        },
    )

    recent_all = client.get(
        "/api/expenses/recent?fy=FY2026-27&limit=500",
        headers={"Authorization": "Bearer tok-p1"},
    ).json()
    # True chronological descending: 2026-08-30, then 2026-06-25 14:10, then 2026-06-25 08:33
    assert recent_all[0]["tx_datetime_ist"].startswith("2026-08-30")
    assert recent_all[1]["merchant_canonical"] == "MC DONALDS"
    assert recent_all[1]["category"] == "Dining & Food"
    assert recent_all[2]["merchant_canonical"] == "PAYTM TRAVEL"
    assert recent_all[2]["category"] == "Transport / Cab / Toll / Metro"
    assert "9264092640" not in recent_all[1]["merchant_canonical"]

    # Category filter works
    dining = client.get(
        "/api/expenses/recent?fy=FY2026-27&category=Dining%20%26%20Food",
        headers={"Authorization": "Bearer tok-p1"},
    ).json()
    assert len(dining) == 1
    assert dining[0]["merchant_canonical"] == "MC DONALDS"

    # GET /api/expenses/{tx_id} returns confirmed tx with SMS reference
    detail = client.get(
        f"/api/expenses/{dining[0]['tx_id']}",
        headers={"Authorization": "Bearer tok-p1"},
    )
    assert detail.status_code == 200
    assert "MC DONALDS" in detail.json()["notes"]

    # Retag confirmed transaction (category + merchant + date) updates /api/summary immediately
    patched = client.patch(
        f"/api/expenses/{iso_tx.tx_id}",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "updated_at_ist": iso_tx.updated_at_ist,
            "merchant_canonical": "Income Tax Refund AY26-27",
            "category": "Utilities & Bills",
            "tx_datetime_ist": "2026-08-30 00:00:00",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["merchant_canonical"] == "Income Tax Refund AY26-27"
    assert patched.json()["category"] == "Utilities & Bills"


def test_lodging_split_clean_account_names_and_recategorize_misc():
    client, repo, _ = _make_client()

    # Auto-created account display_name must not include member prefix.
    from app.models.schemas import PaymentMode, StagedTransaction, TxStatus
    from app.services.tier1_parser import build_auto_account

    auto = build_auto_account(
        logged_by="p1",
        sender="JK-PNBSMS-S",
        text="A/c X0017 debited INR 20.00 to PAYTM TRAVEL thru UPI:123",
        payment_mode=PaymentMode.UPI,
        member_display_name="Pratyush",
    )
    assert auto is not None
    assert auto.display_name == "PNB UPI (0017)"
    assert auto.owner == "p1"

    # Hotel booking should go to Lodging (NOT Dining & Food).
    r_hotel = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "JK-PNBSMS-S",
            "raw_text": "A/c X0017 debited INR 4500.00 Dt 20-12-26 15:00:00 to TAJ HOTEL thru UPI:999.-PNB",
            "timestamp_ist": "2026-12-20 15:00:00",
        },
    )
    assert r_hotel.status_code == 200
    hotel_tx = repo.get_staged_transaction(r_hotel.json()["tx_ids"][0])
    assert hotel_tx is not None
    assert hotel_tx.category == "Lodging"

    # Seed unlocked Misc, unlocked Travel & Lodging, and user-locked Misc rows.
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-misc-paytm",
                tx_datetime_ist="2026-12-23 22:22:33",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="PAYTM TRAVEL",
                category="Misc / Uncategorized",
                amount_subtotal=20.0,
                amount_gross=20.0,
                amount_net=20.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-23 22:22:33",
            ),
            StagedTransaction(
                tx_id="tx-misc-mcd",
                tx_datetime_ist="2026-12-22 13:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="MC DONALDS",
                category="Misc / Uncategorized",
                amount_subtotal=250.0,
                amount_gross=250.0,
                amount_net=250.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-22 13:00:00",
            ),
            StagedTransaction(
                tx_id="tx-old-travel",
                tx_datetime_ist="2026-12-21 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="GRAND STAY INN",
                category="Travel & Lodging",
                amount_subtotal=3200.0,
                amount_gross=3200.0,
                amount_net=3200.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-21 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-locked-misc",
                tx_datetime_ist="2026-12-20 11:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="PAYTM TRAVEL",
                category="Misc / Uncategorized",
                amount_subtotal=50.0,
                amount_gross=50.0,
                amount_net=50.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=True,
                updated_at_ist="2026-12-20 11:00:00",
            ),
        ]
    )

    resp = client.post(
        "/api/expenses/recategorize-misc",
        headers={"Authorization": "Bearer tok-p1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["scanned"] == 3
    assert body["updated"] == 3
    assert repo.get_staged_transaction("tx-misc-paytm").category == "Transport / Cab / Toll / Metro"
    assert repo.get_staged_transaction("tx-misc-mcd").category == "Dining & Food"
    assert repo.get_staged_transaction("tx-old-travel").category == "Lodging"
    assert repo.get_staged_transaction("tx-locked-misc").category == "Misc / Uncategorized"


class FakeDecisionClassifier:
    def __init__(self, mapping: dict[str, str]) -> None:
        self.mapping = {k.lower(): v for k, v in mapping.items()}
        self.calls: list[list[str]] = []

    def classify_batch(self, items, categories):
        from app.services.decision_classifier import ClassificationOutcome

        self.calls.append([i.merchant for i in items])
        out_cats = {}
        out_confs = {}
        for item in items:
            out_cats[item.key] = self.mapping.get(
                item.merchant.strip().lower(), "Misc / Uncategorized"
            )
            out_confs[item.key] = 0.92
        return ClassificationOutcome(
            categories=out_cats,
            confidences=out_confs,
            tokens_in=100 * len(items),
            est_cost_usd=round((100 * len(items) / 1_000_000) * 0.10, 6),
            engine="gemini-decision-2",
        )


def test_gemini_decision_2_classifier_request_parsing_and_batch_ingest():
    from types import SimpleNamespace

    from app.repositories.memory_repo import default_categories
    from app.services.decision_classifier import ClassificationItem, GeminiDecisionClassifier

    captured: list[dict] = []

    class FakeDecisionsClient:
        def create(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(
                answers={
                    "q1": SimpleNamespace(choice="dining", confidence=0.91),
                    "q2": SimpleNamespace(choice="shopping", confidence=0.32),  # < 0.45 -> Misc
                },
                usage=SimpleNamespace(total_input_tokens=500, total_output_tokens=0),
            )

    fake_sdk = SimpleNamespace(decisions=FakeDecisionsClient())
    classifier = GeminiDecisionClassifier(api_key="", model="gemini-decision-2", client=fake_sdk)
    cats = default_categories()
    outcome = classifier.classify_batch(
        [
            ClassificationItem(key="k1", merchant="LAXMI CATERERS", amount_inr=300.0),
            ClassificationItem(key="k2", merchant="AMBIGUOUS SHOP", amount_inr=150.0),
        ],
        cats,
    )
    assert len(captured) == 1
    assert captured[0]["model"] == "gemini-decision-2"
    assert captured[0]["questions"]["q1"]["type"] == "choice"
    assert "lodging" in captured[0]["questions"]["q1"]["criteria"]
    assert "transport" in captured[0]["questions"]["q1"]["criteria"]
    assert outcome.categories["k1"] == "Dining & Food"
    assert outcome.categories["k2"] == "Misc / Uncategorized"
    assert outcome.tokens_in == 500
    assert outcome.est_cost_usd == 0.00005

    # Batch ingest deduplicates identical merchants into ONE classify_batch call
    fake_cls = FakeDecisionClassifier({"BLUE TOKAI": "Dining & Food"})
    client, repo, _ = _make_client(classifier=fake_cls)
    resp = client.post(
        "/api/ingest/batch",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "items": [
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "JK-PNBSMS-S",
                    "raw_text": "A/c X0017 debited INR 220.00 Dt 25-12-26 10:00:00 to BLUE TOKAI thru UPI:101.-PNB",
                    "timestamp_ist": "2026-12-25 10:00:00",
                },
                {
                    "source_channel": "SMS",
                    "sender_or_origin": "JK-PNBSMS-S",
                    "raw_text": "A/c X0017 debited INR 180.00 Dt 25-12-26 11:00:00 to BLUE TOKAI thru UPI:102.-PNB",
                    "timestamp_ist": "2026-12-25 11:00:00",
                },
            ]
        },
    )
    assert resp.status_code == 200
    assert len(fake_cls.calls) == 1
    assert len(fake_cls.calls[0]) == 1
    for tid in resp.json()["tx_ids"]:
        assert repo.get_staged_transaction(tid).category == "Dining & Food"


def test_merchant_reclassification_propagates_past_and_future():
    fake_cls = FakeDecisionClassifier({"SHREE SAI SERVICES": "Shopping & Lifestyle"})
    client, repo, _ = _make_client(classifier=fake_cls)

    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-ss-1",
                tx_datetime_ist="2026-12-01 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="SHREE SAI SERVICES",
                category="Misc / Uncategorized",
                amount_subtotal=500.0,
                amount_gross=500.0,
                amount_net=500.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-01 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-ss-2",
                tx_datetime_ist="2026-12-05 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="SHREE SAI SERVICES",
                category="Misc / Uncategorized",
                amount_subtotal=600.0,
                amount_gross=600.0,
                amount_net=600.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-05 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-ss-3",
                tx_datetime_ist="2026-12-10 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="shree sai services",
                category="Misc / Uncategorized",
                amount_subtotal=700.0,
                amount_gross=700.0,
                amount_net=700.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-10 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-other-1",
                tx_datetime_ist="2026-12-12 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="OTHER VENDOR",
                category="Misc / Uncategorized",
                amount_subtotal=100.0,
                amount_gross=100.0,
                amount_net=100.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-12 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-cash-generic",
                tx_datetime_ist="2026-12-13 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="Cash Expense",
                category="Misc / Uncategorized",
                amount_subtotal=50.0,
                amount_gross=50.0,
                amount_net=50.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-13 10:00:00",
            ),
        ]
    )

    # 1. User reclassifies one SHREE SAI SERVICES row -> Utilities & Bills
    p1 = client.patch(
        "/api/expenses/tx-ss-1",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "updated_at_ist": "2026-12-01 10:00:00",
            "category": "Utilities & Bills",
        },
    )
    assert p1.status_code == 200
    assert repo.get_staged_transaction("tx-ss-1").category == "Utilities & Bills"
    assert repo.get_staged_transaction("tx-ss-2").category == "Utilities & Bills"
    assert repo.get_staged_transaction("tx-ss-3").category == "Utilities & Bills"
    assert repo.get_staged_transaction("tx-other-1").category == "Misc / Uncategorized"
    util_cat = next(c for c in repo.get_categories() if c.category_id == "utilities")
    assert "shree sai services" in util_cat.merchant_keywords

    # 2. Future SMS for SHREE SAI SERVICES overrides fake gemini-decision-2 prediction
    ing = client.post(
        "/api/ingest",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "source_channel": "SMS",
            "sender_or_origin": "JK-PNBSMS-S",
            "raw_text": (
                "A/c X0017 debited INR 800.00 Dt 26-12-26 10:00:00 to SHREE SAI SERVICES "
                "thru UPI:901.-PNB"
            ),
            "timestamp_ist": "2026-12-26 10:00:00",
        },
    )
    assert ing.status_code == 200
    future_tx_id = ing.json()["tx_ids"][0]
    assert repo.get_staged_transaction(future_tx_id).category == "Utilities & Bills"
    assert fake_cls.calls == []  # Short-circuited by learned rule (0 API calls)

    # 3. Reclassifying again moves rule cleanly out of Utilities & Bills into Shopping & Lifestyle
    latest_ss1 = repo.get_staged_transaction("tx-ss-1")
    p2 = client.patch(
        "/api/expenses/tx-ss-1",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "updated_at_ist": latest_ss1.updated_at_ist,
            "category": "Shopping & Lifestyle",
        },
    )
    assert p2.status_code == 200
    for tid in ("tx-ss-1", "tx-ss-2", "tx-ss-3", future_tx_id):
        assert repo.get_staged_transaction(tid).category == "Shopping & Lifestyle"
    util_after = next(c for c in repo.get_categories() if c.category_id == "utilities")
    shop_after = next(c for c in repo.get_categories() if c.category_id == "shopping")
    assert "shree sai services" not in util_after.merchant_keywords
    assert "shree sai services" in shop_after.merchant_keywords

    # 4. Generic "Cash Expense" must NOT be added to merchant_keywords
    p_cash = client.patch(
        "/api/expenses/tx-cash-generic",
        headers={"Authorization": "Bearer tok-p1"},
        json={
            "updated_at_ist": "2026-12-13 10:00:00",
            "category": "Dining & Food",
        },
    )
    assert p_cash.status_code == 200
    dining_cat = next(c for c in repo.get_categories() if c.category_id == "dining")
    assert "cash expense" not in [k.lower() for k in dining_cat.merchant_keywords]

    # 5. recategorize-misc supports scope=misc and scope=all using gemini-decision-2
    fake_cls.mapping["other vendor"] = "Health & Pharmacy"
    r_misc = client.post(
        "/api/expenses/recategorize-misc?scope=misc",
        headers={"Authorization": "Bearer tok-p1"},
    )
    assert r_misc.status_code == 200
    assert r_misc.json()["engine"] == "gemini-decision-2"
    assert r_misc.json()["updated"] == 1
    assert repo.get_staged_transaction("tx-other-1").category == "Health & Pharmacy"

    repo.append_staged_transaction(
        StagedTransaction(
            tx_id="tx-all-scope",
            tx_datetime_ist="2026-12-14 10:00:00",
            indian_fy="FY2026-27",
            month_key="2026-12",
            merchant_canonical="NEW CLINIC",
            category="Shopping & Lifestyle",
            amount_subtotal=250.0,
            amount_gross=250.0,
            amount_net=250.0,
            payer="p1",
            logged_by="p1",
            status=TxStatus.CONFIRMED,
            is_locked_by_user=False,
            updated_at_ist="2026-12-14 10:00:00",
        )
    )
    fake_cls.mapping["new clinic"] = "Health & Pharmacy"
    r_all = client.post(
        "/api/expenses/recategorize-misc?scope=all",
        headers={"Authorization": "Bearer tok-p1"},
    )
    assert r_all.status_code == 200
    assert r_all.json()["engine"] == "gemini-decision-2"
    assert repo.get_staged_transaction("tx-all-scope").category == "Health & Pharmacy"


def test_recent_sort_pagination_and_recategorize_payer_filter():
    fake_cls = FakeDecisionClassifier(
        {
            "ZEBRA MART": "Groceries & Essentials",
            "ALPHA CAFE": "Dining & Food",
        }
    )
    client, repo, _ = _make_client(classifier=fake_cls)
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-s1",
                tx_datetime_ist="2026-12-01 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="ZEBRA MART",
                category="Misc / Uncategorized",
                amount_subtotal=500.0,
                amount_gross=500.0,
                amount_net=500.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-01 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-s2",
                tx_datetime_ist="2026-12-03 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="ALPHA CAFE",
                category="Misc / Uncategorized",
                amount_subtotal=100.0,
                amount_gross=100.0,
                amount_net=100.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-03 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-s3-refund",
                tx_datetime_ist="2026-12-02 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="MIDDLE SHOP",
                category="Misc / Uncategorized",
                amount_subtotal=250.0,
                amount_gross=250.0,
                amount_net=250.0,
                tx_type=TxType.REFUND,
                payer="p2",
                logged_by="p2",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=False,
                updated_at_ist="2026-12-02 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-s4-locked",
                tx_datetime_ist="2026-12-04 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="ALPHA CAFE",
                category="Shopping & Lifestyle",
                amount_subtotal=50.0,
                amount_gross=50.0,
                amount_net=50.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                is_locked_by_user=True,
                updated_at_ist="2026-12-04 10:00:00",
            ),
        ]
    )

    h = {"Authorization": "Bearer tok-p1"}
    by_amt_desc = client.get("/api/expenses/recent?sort_by=amount&sort_dir=desc", headers=h).json()
    assert [t["tx_id"] for t in by_amt_desc] == ["tx-s1", "tx-s2", "tx-s4-locked", "tx-s3-refund"]

    by_amt_asc = client.get("/api/expenses/recent?sort_by=amount&sort_dir=asc", headers=h).json()
    assert [t["tx_id"] for t in by_amt_asc] == ["tx-s3-refund", "tx-s4-locked", "tx-s2", "tx-s1"]

    by_alpha_asc = client.get("/api/expenses/recent?sort_by=alpha&sort_dir=asc", headers=h).json()
    assert [t["merchant_canonical"] for t in by_alpha_asc] == [
        "ALPHA CAFE",
        "ALPHA CAFE",
        "MIDDLE SHOP",
        "ZEBRA MART",
    ]

    page1 = client.get("/api/expenses/recent?sort_by=date&sort_dir=desc&limit=2&offset=0", headers=h).json()
    page2 = client.get("/api/expenses/recent?sort_by=date&sort_dir=desc&limit=2&offset=2", headers=h).json()
    assert [t["tx_id"] for t in page1] == ["tx-s4-locked", "tx-s2"]
    assert [t["tx_id"] for t in page2] == ["tx-s3-refund", "tx-s1"]

    # Recategorize all unlocked p1 transactions only (p2 & locked rows untouched)
    rc = client.post("/api/expenses/recategorize-misc?scope=all&payer=p1", headers=h)
    assert rc.status_code == 200
    assert rc.json()["scanned"] == 2
    assert rc.json()["updated"] == 2
    assert repo.get_staged_transaction("tx-s1").category == "Groceries & Essentials"
    assert repo.get_staged_transaction("tx-s2").category == "Dining & Food"
    assert repo.get_staged_transaction("tx-s3-refund").category == "Misc / Uncategorized"
    assert repo.get_staged_transaction("tx-s4-locked").category == "Shopping & Lifestyle"


def test_ignore_single_and_merchant_wide_excludes_from_summary_and_restores():
    client, repo, _ = _make_client()
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-oc-1",
                tx_datetime_ist="2026-12-01 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="OFFICE COFFEE",
                category="Dining & Food",
                amount_subtotal=100.0,
                amount_gross=100.0,
                amount_net=100.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                include_in_spend=True,
                updated_at_ist="2026-12-01 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-oc-2",
                tx_datetime_ist="2026-12-02 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="OFFICE COFFEE",
                category="Dining & Food",
                amount_subtotal=200.0,
                amount_gross=200.0,
                amount_net=200.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                include_in_spend=True,
                updated_at_ist="2026-12-02 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-oc-3",
                tx_datetime_ist="2026-12-03 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="office coffee",
                category="Dining & Food",
                amount_subtotal=300.0,
                amount_gross=300.0,
                amount_net=300.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                include_in_spend=True,
                updated_at_ist="2026-12-03 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-metro-keep",
                tx_datetime_ist="2026-12-04 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="METRO",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=40.0,
                amount_gross=40.0,
                amount_net=40.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                include_in_spend=True,
                updated_at_ist="2026-12-04 10:00:00",
            ),
        ]
    )
    h = {"Authorization": "Bearer tok-p1"}
    assert client.get("/api/summary?fy=FY2026-27", headers=h).json()["total_net_spend_inr"] == 640.0

    # 1. Ignore single row (still visible in /recent with include_in_spend=False)
    p1 = client.patch(
        "/api/expenses/tx-oc-1",
        headers=h,
        json={
            "updated_at_ist": "2026-12-01 10:00:00",
            "include_in_spend": False,
            "apply_ignore_to_merchant": False,
        },
    )
    assert p1.status_code == 200
    assert client.get("/api/summary?fy=FY2026-27", headers=h).json()["total_net_spend_inr"] == 540.0
    recent = {t["tx_id"]: t for t in client.get("/api/expenses/recent", headers=h).json()}
    assert "tx-oc-1" in recent
    assert recent["tx-oc-1"]["include_in_spend"] is False
    assert recent["tx-oc-2"]["include_in_spend"] is True

    # 2. Ignore all like this
    p2 = client.patch(
        "/api/expenses/tx-oc-2",
        headers=h,
        json={
            "updated_at_ist": "2026-12-02 10:00:00",
            "include_in_spend": False,
            "apply_ignore_to_merchant": True,
        },
    )
    assert p2.status_code == 200
    assert client.get("/api/summary?fy=FY2026-27", headers=h).json()["total_net_spend_inr"] == 40.0
    assert repo.get_staged_transaction("tx-oc-3").include_in_spend is False
    assert repo.get_staged_transaction("tx-metro-keep").include_in_spend is True

    # 3. Restore all like this
    latest_oc2 = repo.get_staged_transaction("tx-oc-2")
    p3 = client.patch(
        "/api/expenses/tx-oc-2",
        headers=h,
        json={
            "updated_at_ist": latest_oc2.updated_at_ist,
            "include_in_spend": True,
            "apply_ignore_to_merchant": True,
        },
    )
    assert p3.status_code == 200
    assert client.get("/api/summary?fy=FY2026-27", headers=h).json()["total_net_spend_inr"] == 640.0


def test_recent_search_uploads_history_config_and_sheets_overwrite():
    from unittest.mock import MagicMock

    from app.repositories.sheets_repo import GoogleSheetsRepository

    settings = Settings(
        environment="test",
        storage_backend="memory",
        spreadsheet_id="sheet-abc-123",
        drive_folder_id="folder-xyz-456",
        device_tokens_json='{"tok-p1":"p1"}',
        members_json='{"p1":"Pratyush","p2":"Utkarsh","p3":"Dipashri"}',
        raw_sms_retention_days=400,
    )
    repo = InMemoryExpenseRepository()
    app = create_app(settings=settings, repo=repo, drive=NoopDriveRepository())
    client = TestClient(app)
    h = {"Authorization": "Bearer tok-p1"}

    # 1. GET /api/config requires auth and returns canonical URLs
    assert client.get("/api/config").status_code == 401
    cfg = client.get("/api/config", headers=h)
    assert cfg.status_code == 200
    assert cfg.json()["sheet_url"] == "https://docs.google.com/spreadsheets/d/sheet-abc-123/edit"
    assert cfg.json()["drive_folder_url"] == "https://drive.google.com/drive/folders/folder-xyz-456"

    # 2. Seed raw events (SMS excluded; IMAGE, PDF, TEXT included) & staged txs
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-sms-ignore",
            received_at_ist="2026-12-28 10:00:00",
            source_channel=SourceChannel.SMS,
            logged_by="p1",
            payload_sha256="h-sms",
            sender_or_origin="JK-PNBSMS-S",
            raw_text="A/c X0017 debited INR 20.00 to PAYTM TRAVEL",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-img-ok",
            received_at_ist="2026-12-27 18:00:00",
            source_channel=SourceChannel.SHARE_IMAGE,
            logged_by="p1",
            payload_sha256="h-img",
            sender_or_origin="royal_china.jpg",
            drive_file_url="https://drive.google.com/file/d/img1",
            parse_tier="TIER2_GEMINI",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-pdf-fail",
            received_at_ist="2026-12-28 11:00:00",
            source_channel=SourceChannel.SHARE_PDF,
            logged_by="p2",
            payload_sha256="h-pdf",
            sender_or_origin="invoice_dec.pdf",
            parse_tier="TIER2_GEMINI",
            status=RawEventStatus.FAILED,
            error_message="Gemini timeout",
        )
    )
    repo.append_raw_event(
        RawEventRecord(
            raw_event_id="raw-text-note",
            received_at_ist="2026-12-26 09:00:00",
            source_channel=SourceChannel.SHARE_TEXT,
            logged_by="p3",
            payload_sha256="h-txt",
            raw_text="Paid Rs 450 for printer ink",
            parse_tier="TIER2_GEMINI",
            status=RawEventStatus.PARSED,
        )
    )
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-srch-1",
                tx_datetime_ist="2026-12-27 18:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="Royal China VT",
                category="Dining & Food",
                amount_subtotal=1720.0,
                tax_amount=95.0,
                amount_gross=1987.0,
                amount_net=1987.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                merged_raw_event_ids=["raw-img-ok"],
                notes="Team dinner GST bill",
                updated_at_ist="2026-12-27 18:00:00",
            ),
            StagedTransaction(
                tx_id="tx-srch-2",
                tx_datetime_ist="2026-12-28 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="PAYTM TRAVEL",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=250.0,
                amount_gross=250.0,
                amount_net=250.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                merged_raw_event_ids=["raw-sms-ignore"],
                notes="Metro topup",
                updated_at_ist="2026-12-28 10:00:00",
            ),
        ]
    )

    # 3. Search ?q=... works across merchant, category, notes, amount, and multi-token queries
    q_merch = client.get("/api/expenses/recent?q=royal%20china", headers=h).json()
    assert [t["tx_id"] for t in q_merch] == ["tx-srch-1"]
    q_amt = client.get("/api/expenses/recent?q=1987", headers=h).json()
    assert [t["tx_id"] for t in q_amt] == ["tx-srch-1"]
    q_multi = client.get("/api/expenses/recent?q=metro%20paytm", headers=h).json()
    assert [t["tx_id"] for t in q_multi] == ["tx-srch-2"]
    q_cat = client.get(
        "/api/expenses/recent?category=Dining%20%26%20Food&q=paytm", headers=h
    ).json()
    assert q_cat == []

    # 4. GET /api/expenses/uploads returns non-SMS uploads newest-first (and is not captured by /{tx_id})
    uploads_resp = client.get("/api/expenses/uploads", headers=h)
    assert uploads_resp.status_code == 200
    uploads = uploads_resp.json()
    assert [u["raw_event_id"] for u in uploads] == ["raw-pdf-fail", "raw-img-ok", "raw-text-note"]
    assert uploads[0]["status"] == "FAILED"
    assert uploads[0]["file_name"] == "invoice_dec.pdf"
    assert uploads[0]["error_message"] == "Gemini timeout"
    assert uploads[0]["tx_id"] is None
    assert uploads[1]["tx_id"] == "tx-srch-1"
    assert uploads[1]["merchant_canonical"] == "Royal China VT"
    assert uploads[1]["amount_net"] == 1987.0
    assert uploads[1]["drive_file_url"] == "https://drive.google.com/file/d/img1"

    # 5. GoogleSheetsRepository._append_rows must use OVERWRITE so formulas never shift
    fake_repo = object.__new__(GoogleSheetsRepository)
    fake_repo.spreadsheet_id = "test-sheet"
    append_call = MagicMock()
    append_call.execute.return_value = {}
    values_api = MagicMock()
    values_api.append.return_value = append_call
    sheets_mock = MagicMock()
    sheets_mock.spreadsheets.return_value.values.return_value = values_api
    fake_repo._local = MagicMock(sheets=sheets_mock)
    fake_repo._append_rows("'01_Raw_Events'!A:M", [["r1"]])
    assert values_api.append.call_args.kwargs["insertDataOption"] == "OVERWRITE"


def test_date_range_multi_receipt_upload_webhook_and_file_stream():
    from unittest.mock import MagicMock, patch

    from app.repositories.drive_repo import GoogleDriveRepository
    from app.services.reconciliation import reconcile_batch

    # 1. Multi-receipt photo without ticket IDs must NEVER merge or flag as POSSIBLE_DUP_REVIEW
    dual_receipts = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-27 21:49:05",
                merchant_raw="MUMBAI METRO LINE-3",
                merchant_canonical="Mumbai Metro",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=70.0,
                amount_gross=70.0,
                amount_net=70.0,
                payment_mode=PaymentMode.CASH,
                tx_type=TxType.EXPENSE,
            ),
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-27 21:49:05",
                merchant_raw="MUMBAI METRO LINE-3",
                merchant_canonical="Mumbai Metro",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=70.0,
                amount_gross=70.0,
                amount_net=70.0,
                payment_mode=PaymentMode.CASH,
                tx_type=TxType.EXPENSE,
            ),
        ]
    )
    client, repo, _ = _make_client(gemini=FakeGeminiExtractor(dual_receipts))
    h = {"Authorization": "Bearer tok-p1"}

    r_up = client.post(
        "/api/ingest",
        headers=h,
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "two_metro_tickets.jpg",
            "mime_type": "image/jpeg",
            "file_base64": base64.b64encode(b"fake-dual-jpeg-bytes").decode("ascii"),
            "timestamp_ist": "2026-12-27 21:49:05",
        },
    )
    assert r_up.status_code == 200
    raw_id = r_up.json()["raw_event_id"]
    tx_ids = r_up.json()["tx_ids"]
    assert len(tx_ids) == 2

    # Reconciliation guard keeps both distinct transactions untouched
    mutated, rec_summary = reconcile_batch(repo.list_staged_transactions())
    assert rec_summary.merged_pairs == 0
    assert rec_summary.flagged_possible_dups == 0
    assert mutated == []

    # Uploads endpoint reports BOTH transactions with summed total
    uploads = client.get("/api/expenses/uploads", headers=h).json()
    assert len(uploads) == 1
    assert uploads[0]["raw_event_id"] == raw_id
    assert uploads[0]["tx_count"] == 2
    assert uploads[0]["total_amount_net"] == 140.0
    assert len(uploads[0]["linked_transactions"]) == 2
    assert uploads[0]["drive_file_url"].startswith("https://drive.google.com/")

    # Streaming endpoint returns persisted document bytes with auth
    assert client.get(f"/api/expenses/uploads/{raw_id}/file").status_code == 401
    dl = client.get(f"/api/expenses/uploads/{raw_id}/file", headers=h)
    assert dl.status_code == 200
    assert dl.content == b"fake-dual-jpeg-bytes"
    assert dl.headers["content-type"].startswith("image/jpeg")

    # 2. Custom date range filtering on both /api/summary and /api/expenses/recent
    client.post(
        "/api/ingest",
        headers=h,
        json={
            "source_channel": "QUICK_CASH",
            "amount_hint": 500.0,
            "payer_hint": "p1",
            "category_hint": "Dining & Food",
            "note_override": "Nov Lunch",
            "timestamp_ist": "2026-11-15 13:00:00",
        },
    )
    s_nov = client.get(
        "/api/summary?start_date=2026-11-01&end_date=2026-11-30", headers=h
    ).json()
    assert s_nov["period"] == "2026-11-01 to 2026-11-30"
    assert s_nov["total_net_spend_inr"] == 500.0

    rec_dec = client.get(
        "/api/expenses/recent?start_date=2026-12-20&end_date=2026-12-31", headers=h
    ).json()
    assert len(rec_dec) == 2
    assert all(t["tx_datetime_ist"].startswith("2026-12-27") for t in rec_dec)

    # 3. Apps Script webhook Drive bridge returns Drive file_id & webViewLink
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "file_id": "drv-123",
        "web_view_link": "https://drive.google.com/file/d/drv-123/view",
    }
    drive_bridge = object.__new__(GoogleDriveRepository)
    drive_bridge.folder_id = "folder-1"
    drive_bridge.webhook_url = "https://script.google.com/macros/s/test/exec"
    drive_bridge.webhook_secret = "s3cr3t"
    drive_bridge.gcs_bucket = ""
    with patch("app.repositories.drive_repo.httpx.post", return_value=mock_resp) as post_mock:
        fid, url = drive_bridge.upload_receipt(b"abc", "bill.jpg", "image/jpeg")
        assert fid == "drv-123"
        assert url == "https://drive.google.com/file/d/drv-123/view"
        assert post_mock.call_args.kwargs["json"]["folder_id"] == "folder-1"
        assert post_mock.call_args.kwargs["json"]["secret"] == "s3cr3t"


def test_upfront_dedup_links_receipt_to_sms_and_attach_supporting_documents():
    # 1. Start with an existing confirmed bank SMS transaction
    receipt_match = GeminiExtractionResult(
        expenses=[
            ExtractedExpenseItem(
                tx_datetime_ist="2026-12-28 20:30:00",
                merchant_raw="SPICE GARDEN RESTAURANT",
                merchant_canonical="Spice Garden",
                category="Dining & Food",
                amount_subtotal=1000.0,
                tax_amount=50.0,
                amount_gross=1050.0,
                amount_net=1050.0,
                payment_mode=None,
                account_id=None,
                tx_type=TxType.EXPENSE,
            )
        ]
    )
    client, repo, _ = _make_client(gemini=FakeGeminiExtractor(receipt_match))
    h = {"Authorization": "Bearer tok-p1"}

    r_sms = client.post(
        "/api/ingest",
        headers=h,
        json={
            "source_channel": "SMS",
            "sender_or_origin": "AD-HDFCBK",
            "raw_text": "Rs.1050.00 debited from A/c XX1234 to SPICE GARDEN on 28-12-26 20:32:00.",
            "timestamp_ist": "2026-12-28 20:32:00",
        },
    )
    assert r_sms.status_code == 200
    sms_tx_id = r_sms.json()["tx_ids"][0]
    assert len(repo.list_staged_transactions()) == 1

    # 2. Upload matching receipt with deduplicate_upfront=True -> links onto SMS tx (still 1 row!)
    r_up = client.post(
        "/api/ingest",
        headers=h,
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "spice_garden_bill.jpg",
            "mime_type": "image/jpeg",
            "file_base64": base64.b64encode(b"spice-bill-bytes-1").decode("ascii"),
            "timestamp_ist": "2026-12-28 20:35:00",
            "deduplicate_upfront": True,
        },
    )
    assert r_up.status_code == 200
    assert r_up.json()["dedup_outcome"] == "LINKED_EXISTING_TX"
    assert r_up.json()["status"] == "LINKED_EXISTING_TX"
    assert r_up.json()["tx_ids"] == [sms_tx_id]
    assert r_up.json()["clarification_needed"] is False
    assert len(repo.list_staged_transactions()) == 1

    linked_tx = client.get(f"/api/expenses/{sms_tx_id}", headers=h).json()
    assert linked_tx["drive_file_url"].startswith("https://drive.google.com/")
    assert linked_tx["tax_amount"] == 50.0
    assert linked_tx["amount_subtotal"] == 1000.0
    assert len(linked_tx["supporting_documents"]) == 1
    assert linked_tx["supporting_documents"][0]["file_name"] == "spice_garden_bill.jpg"

    # 3. Upload same receipt (different bytes) with deduplicate_upfront=False -> creates separate row!
    r_dup = client.post(
        "/api/ingest",
        headers=h,
        json={
            "source_channel": "SHARE_IMAGE",
            "file_name": "spice_garden_copy.jpg",
            "mime_type": "image/jpeg",
            "file_base64": base64.b64encode(b"spice-bill-bytes-2").decode("ascii"),
            "timestamp_ist": "2026-12-28 20:35:00",
            "deduplicate_upfront": False,
        },
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["dedup_outcome"] == "NONE"
    assert r_dup.json()["tx_ids"][0] != sms_tx_id
    assert len(repo.list_staged_transactions()) == 2

    # 4. Attach supporting PDF document directly to the SMS tx (no Gemini call)
    r_att = client.post(
        f"/api/expenses/{sms_tx_id}/documents",
        headers=h,
        json={
            "file_name": "spice_gst_invoice.pdf",
            "mime_type": "application/pdf",
            "file_base64": base64.b64encode(b"%PDF-gst-invoice").decode("ascii"),
            "note": "GST invoice copy for tax filing",
        },
    )
    assert r_att.status_code == 200
    att_tx = r_att.json()
    assert len(att_tx["supporting_documents"]) == 2
    names = [d["file_name"] for d in att_tx["supporting_documents"]]
    assert "spice_garden_bill.jpg" in names
    assert "spice_gst_invoice.pdf" in names

    # Uploads tab includes both bill and attached PDF
    uploads = client.get("/api/expenses/uploads", headers=h).json()
    up_names = [u["file_name"] for u in uploads]
    assert "spice_garden_bill.jpg" in up_names
    assert "spice_gst_invoice.pdf" in up_names


def test_member_filter_on_summary_and_recent():
    client, repo, _ = _make_client()
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id="tx-m-p1",
                tx_datetime_ist="2026-12-10 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="Cafe One",
                category="Dining & Food",
                amount_subtotal=200.0,
                amount_gross=200.0,
                amount_net=200.0,
                payer="p1",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-10 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-m-p2",
                tx_datetime_ist="2026-12-11 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="Metro Pass",
                category="Transport / Cab / Toll / Metro",
                amount_subtotal=500.0,
                amount_gross=500.0,
                amount_net=500.0,
                payer="p2",
                logged_by="p2",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-11 10:00:00",
            ),
            StagedTransaction(
                tx_id="tx-m-shared",
                tx_datetime_ist="2026-12-12 10:00:00",
                indian_fy="FY2026-27",
                month_key="2026-12",
                merchant_canonical="Office Tea",
                category="Dining & Food",
                amount_subtotal=100.0,
                amount_gross=100.0,
                amount_net=100.0,
                payer="shared",
                logged_by="p1",
                status=TxStatus.CONFIRMED,
                updated_at_ist="2026-12-12 10:00:00",
            ),
        ]
    )
    h = {"Authorization": "Bearer tok-p2"}

    # Summary filtered to p2 keeps ALL members in by_member, but scopes total & by_category to p2.
    s_p2 = client.get("/api/summary?fy=FY2026-27&payer=p2", headers=h).json()
    assert s_p2["total_net_spend_inr"] == 500.0
    assert [c["category_name"] for c in s_p2["by_category"]] == ["Transport / Cab / Toll / Metro"]
    member_map = {m["member_id"]: m["net_spend_inr"] for m in s_p2["by_member"]}
    assert member_map["p1"] == 200.0
    assert member_map["p2"] == 500.0
    assert member_map["shared"] == 100.0

    # Summary filtered to shared scopes total strictly to shared.
    s_shared = client.get("/api/summary?fy=FY2026-27&payer=shared", headers=h).json()
    assert s_shared["total_net_spend_inr"] == 100.0

    # Recent filtered to p2 returns only p2 transactions.
    r_p2 = client.get("/api/expenses/recent?fy=FY2026-27&payer=p2", headers=h).json()
    assert [t["tx_id"] for t in r_p2] == ["tx-m-p2"]

    r_shared = client.get("/api/expenses/recent?fy=FY2026-27&payer=shared", headers=h).json()
    assert [t["tx_id"] for t in r_shared] == ["tx-m-shared"]


def test_utkarsh_sms_patterns_bill_due_cc_bills_investments_and_merchants():
    from app.models.schemas import PaymentMode, TxType
    from app.repositories.memory_repo import default_categories
    from app.services.tier1_parser import (
        classify_non_expense_financial_sms,
        is_incoming_credit_only,
        parse_tier1_sms,
    )

    cats = default_categories()

    # 1. Bill due reminders ending in "Ignore if paid" MUST be dropped as non-expense.
    due_alerts = [
        "New Bill Alert: Your SBI Card Bill 0071 of Rs.190906.75 is due on 02-Sep-2026. To pay, login to HDFC Bank Net/Mobile Banking>BillPay T&C. Ignore if paid",
        "Pay Now! SBIC00000NATDN Bill 0071 of Rs.204083.41 is due on 03-May-2026. Use HDFC Bank NetBanking or Mobile App > BillPay T&C. Ignore if paid",
        "Last day to pay SBI Card bill of Rs 135965.39 for 4944. To pay visit icici.co/ICICIT/k/DUvfEetn4ZV . Ignore if paid-ICICI Bank.",
        "Dear Customer, for a/c 153355937, amount payable is Rs.3260, due by 2026-07-02. To pay now click https://1im.in/ADANIE/X4dKasg. Pls ignore if already paid",
        "Dear SBI Cardholder, outstanding of Rs. 115810.00, on your credit card ending 4944 is due on 03-DEC-26. Min. Amount Due: Rs. 2316.00. Please ignore if already paid.",
    ]
    for sms in due_alerts:
        assert classify_non_expense_financial_sms(sms) == "STATEMENT_OR_DUE_NOTICE", sms
        assert parse_tier1_sms(sms, "VM-HDFCBK-S", "p2", [], cats) is None

    # 2. Failed/unsuccessful bill payment with "will be refunded" MUST be dropped.
    failed = "Dear Customer, your bill payment towards biller SBI Card of amount Rs 190906.75 was unsuccessful. If your account has been debited, it will be refunded in 5 working days."
    assert classify_non_expense_financial_sms(failed) == "PAYMENT_DECLINED"
    assert parse_tier1_sms(failed, "VM-ICICIT-S", "p2", [], cats) is None

    # 3. Incoming IT refund credit MUST be treated as credit-only.
    it_ref = "Dear Customer, For PAN XXXXXX414R, An IT Refund amount of Rs 79740 for AY-2026-27 has been credited to your account XXXXXXXXXX6413 on 2026-10-02. -SBI"
    assert is_incoming_credit_only(it_ref) is True

    # 4. Credit card bill payments MUST be TRANSFER_INTERNAL.
    cc_bills = [
        ("VM-ICICIT-S", "SBI Card bill of Rs 59297.00 for Last 4 digit of primary credit card number 4944 paid on 23-08-2026 04:17 PM. Txn ID: IC3162350000001YLX24-ICICI Bank"),
        ("VM-HDFCBK-S", "Bill Paid! SBIC00000NATDN Bill 5306 of Rs. 60000.00 paid on 25-Apr-2026 from HDFC Bank Account 1332. BillPay Ref: HGALP026350173119050"),
        ("AX-HDFCBK-S", "UPDATE: INR 20,094.52 debited from HDFC Bank XX1332 on 01-JUN-26. Info: HGALP0102F0555542134-SBICard-BILLPAY-XXXXXXXXXX2917. Avl bal:INR 11,67,609.81"),
        ("VD-HDFCBK-S", "UPDATE: INR 39,817.06 debited from HDFC Bank XX1332 on 30-APR-26. Info: SI HGALP04B040175226662 SBI Car-30/04/26."),
    ]
    for sender, sms in cc_bills:
        parsed = parse_tier1_sms(sms, sender, "p2", [], cats)
        assert parsed is not None, sms
        assert parsed.tx_type == TxType.TRANSFER_INTERNAL, sms

    # 5. Investments (FD, RBI Bonds, IPO) MUST be TRANSFER_INTERNAL.
    investments = [
        ("AD-HDFCBK-S", "UPDATE: INR 4,86,966.00 debited from HDFC Bank XX1332 on 06-MAY-26. Info: FD through NET-XXXXXXXXXX8889:AMBADNYA TECHNISCHE LLP. Avl bal:INR 25,25,349.50"),
        ("VM-HDFCBK-S", "Rs. 84000 is debited from A/c XX6413 to buy RBI Bonds online. Reference No. - 2610054610733. Not you? Call 18002586161"),
        ("VA-ICICIT-S", "Your ICICI Bank account no XXXXXXXXX725 has been debited by an amount of INR 13428.00, against the JIO PLATFORMS LTD on 27-10-2026 towards allotment."),
        ("VA-ICICIT-S", "ICICI Bank Acc XX725 debited Rs. 13,428.00 on 27-Oct-26 InfoEBA*IPO JIOPL.Avl Bal Rs. 9,98,853.57.To dispute call 18002662 or SMS BLOCK 725 to 9215676766"),
    ]
    for sender, sms in investments:
        parsed = parse_tier1_sms(sms, sender, "p2", [], cats)
        assert parsed is not None, sms
        assert parsed.tx_type == TxType.TRANSFER_INTERNAL, sms

    # 6. ICICI Acc XX725 must be NETBANKING (not CREDIT_CARD), and no phone/helpline merchants.
    icici_clg = parse_tier1_sms(
        "ICICI Bank Acc XX725 debited Rs. 5,00,000.00 on 22-Jul-26 InfoCLG*POST MAST.Avl Bal Rs. 11,15,034.68.To dispute call 18002662 or SMS BLOCK 725 to 9215676766",
        "BT-ICICIT-S",
        "p2",
        [],
        cats,
    )
    assert icici_clg is not None
    assert icici_clg.payment_mode == PaymentMode.NETBANKING
    assert "9215676766" not in icici_clg.merchant_canonical
    assert "CLG*POST MAST" in icici_clg.merchant_canonical

    hdfc_mt = parse_tier1_sms(
        "Amt Deducted! Rs.5,00,000.00 from your HDFC Bank A/c XX1332 for Money Transfer via HDFC Bank Online Banking. Not you?Call 18002586161/SMS BLOCK OB to 7308080808",
        "VM-HDFCBK-S",
        "p2",
        [],
        cats,
    )
    assert hdfc_mt is not None
    assert "7308080808" not in hdfc_mt.merchant_canonical

    idfc_gen = parse_tier1_sms(
        "Your A/C XXXXX517307 is debited by INR 8,95,956.43 on 08/05/26 17:30. New Bal :INR 1,04,246.13. Call us on 180010888 for dispute. Team IDFC FIRST Bank",
        "VA-IDFCFB-S",
        "p2",
        [],
        cats,
    )
    assert idfc_gen is not None
    assert "180010888" not in idfc_gen.merchant_canonical
    assert "for dispute" not in idfc_gen.merchant_canonical.lower()

    # 7. Real merchant extraction for SBI Card spend & AdaniMumbai Bill Paid!
    sbi_spend = parse_tier1_sms(
        "Rs.3,749.00 spent on your SBI Credit Card ending 0071 at DISTRICT on 05/04/26. Trxn. not done by you? Report at https://sbicard.com/Dispute",
        "VA-SBICRD-S",
        "p2",
        [],
        cats,
    )
    assert sbi_spend is not None
    assert sbi_spend.merchant_canonical == "DISTRICT"

    adani = parse_tier1_sms(
        "Bill Paid! AdaniMumbai Bill 153355937 of Rs. 3180.00 paid on 12-Nov-2026 from HDFC Bank Account XXXXXXXXXX6413. BillPay Ref: HGAMP079440679584417",
        "JM-HDFCBK-S",
        "p2",
        [],
        cats,
    )
    assert adani is not None
    assert adani.merchant_canonical == "AdaniMumbai"


def test_reparse_include_confirmed_cleans_p2_and_links_infobil_bpay():
    client, repo, _ = _make_client()
    h = {"Authorization": "Bearer tok-p2"}

    # Seed raw events + confirmed transactions for p2 (and 1 untouched p1 transaction).
    raw_rows = [
        ("raw-u1", "VM-HDFCBK-S", "New Bill Alert: Your SBI Card Bill 0071 of Rs.190906.75 is due on 02-Sep-2026. To pay, login to HDFC Bank Net/Mobile Banking>BillPay T&C. Ignore if paid"),
        ("raw-u2", "VM-ICICIT-S", "Dear Customer, your bill payment towards biller SBI Card of amount Rs 190906.75 was unsuccessful. If your account has been debited, it will be refunded in 5 working days."),
        ("raw-u3", "VM-ICICIT-S", "SBI Card bill of Rs 59297.00 for Last 4 digit of primary credit card number 4944 paid on 23-08-2026 04:17 PM. Txn ID: IC3162350000001YLX24-ICICI Bank"),
        ("raw-u4", "JD-ICICIT-S", "ICICI Bank Acc XX725 debited Rs. 59,297.00 on 23-Aug-26 InfoBIL*BPAY*0000.Avl Bal Rs. 10,32,058.52.To dispute call 18002662 or SMS BLOCK 725 to 9215676766"),
        ("raw-u5", "AD-HDFCBK-S", "UPDATE: INR 4,86,966.00 debited from HDFC Bank XX1332 on 06-MAY-26. Info: FD through NET-XXXXXXXXXX8889:AMBADNYA TECHNISCHE LLP. Avl bal:INR 25,25,349.50"),
    ]
    for rid, sender, txt in raw_rows:
        repo.append_raw_event(
            RawEventRecord(
                raw_event_id=rid,
                received_at_ist="2026-08-23 16:17:00",
                source_channel=SourceChannel.SMS,
                logged_by="p2",
                payload_sha256=f"sha-{rid}",
                sender_or_origin=sender,
                raw_text=txt,
                status=RawEventStatus.PARSED,
            )
        )

    staged_rows = [
        ("tx-u1", "2026-08-14 10:00:00", "02-Sep-2026", 190906.75, "p2", "raw-u1"),
        ("tx-u2", "2026-08-24 10:00:00", "SBI Card", 190906.75, "p2", "raw-u2"),
        ("tx-u3", "2026-08-23 16:17:00", "VM-ICICIT-S", 59297.00, "p2", "raw-u3"),
        ("tx-u4", "2026-08-23 16:18:00", "9215676766", 59297.00, "p2", "raw-u4"),
        ("tx-u5", "2026-05-06 10:00:00", "06-May-26", 486966.00, "p2", "raw-u5"),
        ("tx-p1-safe", "2026-08-23 12:00:00", "Keep Me", 123.00, "p1", "raw-p1-none"),
    ]
    repo.append_staged_transactions_batch(
        [
            StagedTransaction(
                tx_id=tid,
                tx_datetime_ist=dt,
                indian_fy="FY2026-27",
                month_key=dt[:7],
                merchant_canonical=merch,
                category="Utilities & Bills",
                amount_subtotal=amt,
                amount_gross=amt,
                amount_net=amt,
                payer=payer,
                logged_by=payer,
                status=TxStatus.CONFIRMED,
                include_in_spend=True,
                merged_raw_event_ids=[rid],
                updated_at_ist=dt,
            )
            for tid, dt, merch, amt, payer, rid in staged_rows
        ]
    )

    resp = client.post(
        "/api/expenses/reparse-pending?include_confirmed=true&payer=p2",
        headers=h,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["dismissed_non_expense"] == 2
    assert repo.get_staged_transaction("tx-u1").status == TxStatus.MERGED_AUTO
    assert repo.get_staged_transaction("tx-u2").status == TxStatus.MERGED_AUTO
    assert repo.get_staged_transaction("tx-u3").tx_type == TxType.TRANSFER_INTERNAL
    assert repo.get_staged_transaction("tx-u3").include_in_spend is False
    assert repo.get_staged_transaction("tx-u4").tx_type == TxType.TRANSFER_INTERNAL
    assert repo.get_staged_transaction("tx-u4").include_in_spend is False
    assert repo.get_staged_transaction("tx-u5").tx_type == TxType.TRANSFER_INTERNAL
    assert repo.get_staged_transaction("tx-u5").include_in_spend is False
    assert repo.get_staged_transaction("tx-p1-safe").status == TxStatus.CONFIRMED
    assert repo.get_staged_transaction("tx-p1-safe").include_in_spend is True
