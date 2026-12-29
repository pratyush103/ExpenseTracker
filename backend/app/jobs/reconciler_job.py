"""Cloud Run Job 1: Batch reconciliation, FAILED retry queue, replay, and 365+ day retention."""

from __future__ import annotations

import argparse
import uuid
from datetime import timedelta

from app.config import Settings, get_settings
from app.logging_utils import format_ist, get_logger, log_event, now_ist
from app.models.schemas import AuditLogEntry, RawEventStatus
from app.repositories import BaseExpenseRepository, LockHeldError
from app.repositories.sheets_repo import GoogleSheetsRepository
from app.services.reconciliation import reconcile_batch

logger = get_logger("app.jobs.reconciler")


def run_reconciler(
    repo: BaseExpenseRepository,
    settings: Settings,
    replay_from: str | None = None,
    replay_to: str | None = None,
    purge_expired_sms: bool = False,
    holder: str | None = None,
) -> dict[str, int]:
    """Run one exclusive reconciler pass."""
    lock_holder = holder or f"reconciler-{uuid.uuid4().hex[:8]}"
    if not repo.acquire_job_lock("expense-reconciler-job", lock_holder, ttl_seconds=300):
        raise LockHeldError("expense-reconciler-job lock is already held by another run.")

    try:
        # 1. Retry FAILED raw events up to 3 times before escalating.
        retried = 0
        escalated = 0
        for ev in repo.list_raw_events():
            if ev.status == RawEventStatus.FAILED:
                if ev.retry_count < 3:
                    ev.retry_count += 1
                    retried += 1
                else:
                    ev.status = RawEventStatus.FAILED_MANUAL
                    escalated += 1
                repo.update_raw_event(ev)

        # 2. Reconcile staged transactions (optionally filtered by replay date window).
        all_txs = repo.list_staged_transactions()
        if replay_from or replay_to:
            all_txs = [
                tx
                for tx in all_txs
                if (not replay_from or tx.tx_datetime_ist[:10] >= replay_from)
                and (not replay_to or tx.tx_datetime_ist[:10] <= replay_to)
            ]

        mutated, summary = reconcile_batch(all_txs)
        for tx in mutated:
            repo.update_staged_transaction(tx)

        # 3. Enforce >= 365 days retention floor before any optional purge.
        purged = 0
        if purge_expired_sms:
            retention_days = max(365, settings.raw_sms_retention_days)
            cutoff = format_ist(now_ist() - timedelta(days=retention_days))
            purged = repo.delete_raw_events_before(cutoff)

        stats = {
            "merged_pairs": summary.merged_pairs,
            "flagged_possible_dups": summary.flagged_possible_dups,
            "retried_events": retried,
            "escalated_manual": escalated,
            "purged_raw_sms": purged,
        }
        repo.append_audit_log(
            AuditLogEntry(
                log_id=f"rec-{uuid.uuid4().hex[:10]}",
                timestamp_ist=format_ist(),
                component="expense-reconciler-job",
                action="RUN_COMPLETED",
                details=str(stats),
            )
        )
        log_event(logger, "reconciler_completed", **stats)
        return stats
    finally:
        repo.release_job_lock("expense-reconciler-job", lock_holder)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Family Expense Tracker reconciler job.")
    parser.add_argument("--replay-from", default=None)
    parser.add_argument("--replay-to", default=None)
    parser.add_argument("--purge-expired-sms", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    if settings.storage_backend != "sheets" or not settings.spreadsheet_id:
        raise SystemExit(
            "STORAGE_BACKEND=sheets and SPREADSHEET_ID are required for Cloud Run Job."
        )
    repo = GoogleSheetsRepository(settings.spreadsheet_id)
    run_reconciler(
        repo=repo,
        settings=settings,
        replay_from=args.replay_from,
        replay_to=args.replay_to,
        purge_expired_sms=args.purge_expired_sms,
    )


if __name__ == "__main__":
    main()
