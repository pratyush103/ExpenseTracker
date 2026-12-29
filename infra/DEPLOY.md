# GCP Deployment & FinOps Runbook (`asia-south1`)

Follow this checklist once your dedicated GCP project (with Google AI Pro credits attached) and `gcloud` CLI are ready.

> **Mandatory CLI Safety Check:** Always validate exact flags locally with `gcloud help <leaf_command>` before executing any command below.

## FinOps Guardrails (Target: ₹0 Net Monthly Out-of-Pocket)

- **Region:** `asia-south1` (Mumbai)
- **Billing Alerts:** Configure Cloud Billing budgets at **$1**, **$5**, and **$8** and set an AI Studio spend cap.
- **Single Container Image:** `backend/Dockerfile` builds one slim Python 3.12 image reused by `expense-api`, `expense-reconciler-job`, and `expense-gmail-poller-job`.
- **Artifact Registry Cap:** Apply `infra/cleanup-policy.json` (keeps **2** recent versions; target `< 0.5 GiB`).
- **Secret Manager Cap:** Keep total active secret versions `<= 6` (rotate by destroying superseded versions).
- **Cloud Scheduler Cap:** Max **2–3** jobs total (`expense-reconciler-job` every 30 min, `expense-gmail-poller-job` every 30 min).
- **Service Account Security:** Create `expense-runner-sa` with `roles/secretmanager.secretAccessor` only — **never** export JSON keys. Share the target Google Sheet and Drive folder directly with `expense-runner-sa@<PROJECT_ID>.iam.gserviceaccount.com`.

## Mandatory 4-Step `gcloud` Workflow

For every leaf command you plan to run:
1. **Step 1 — Syntax Validation:** Run `gcloud help <leaf_command>`.
2. **Step 2 — Parameter Verification:** Confirm required flags (`--project`, `--region`/`--location`, `--quiet`) and whether `--dry-run` / `--validate-only` exists.
3. **Step 3 — Dry-Run Proposal:** Run with `--dry-run` / `--validate-only` when supported.
4. **Step 4 — Execution:** Execute single commands with `--quiet` and explicit `--project=<PROJECT_ID>` (remember IAM/API enablement/billing changes require explicit human approval).

## Deployment Sequence

1. **Verify Project & Billing:** Confirm your `$10/mo` Google AI Pro credit is linked in Cloud Billing and Prepay balance `> $0`.
2. **Enable Required APIs (user-approved):** Cloud Run Admin, Artifact Registry, Secret Manager, Cloud Scheduler, Google Sheets, Google Drive, Gmail API (optional for Phase 3).
3. **Create Runtime Service Account & Grant `roles/secretmanager.secretAccessor`.**
4. **Provision the 9-Tab Google Sheet & Drive Folder:**
   - Copy `sheets/seed_example.json` to `sheets/seed_private.json` (gitignored) and fill real account details.
   - Run `python sheets/provision_workbook.py --seed sheets/seed_private.json --service-account-email expense-runner-sa@<PROJECT_ID>.iam.gserviceaccount.com`.
5. **Create Secrets (max 6 active versions):**
   - `expense-spreadsheet-id`
   - `expense-drive-folder-id`
   - `expense-gemini-api-key`
   - `expense-device-tokens` (JSON mapping random Bearer tokens to `p1`, `p2`, `p3`)
   - `expense-gmail-refresh-token` (optional, Phase 3)
6. **Build & Push Single Container Image:**
   - Create Artifact Registry Docker repo `expense-tracker` in `asia-south1`.
   - Apply `infra/cleanup-policy.json` (validate via `gcloud help artifacts repositories set-cleanup-policies`).
   - Build/push `backend/Dockerfile` to `asia-south1-docker.pkg.dev/<PROJECT_ID>/expense-tracker/backend:<TAG>`.
7. **Deploy Declarative Manifests:**
   - Replace `REPLACE_PROJECT_ID` and `REPLACE_TAG` locally in copies of `infra/service.yaml`, `infra/reconciler-job.yaml`, and `infra/gmail-poller-job.yaml`.
   - Replace via `gcloud run services replace` and `gcloud run jobs replace` (validate leaf syntax with `gcloud help` first).
8. **Schedule Jobs (<= 3 total):** Create HTTP scheduler triggers for `expense-reconciler-job` (every 30 min) and optionally `expense-gmail-poller-job` (every 15–30 min).
9. **Post-Deploy FinOps Verification:**
   - Confirm Artifact Registry total size `< 0.5 GiB` (`gcloud artifacts docker images list --limit=20`).
   - Confirm Cloud Scheduler job count `<= 3` (`gcloud scheduler jobs list --limit=10`).
   - Confirm Secret Manager active versions `<= 6`.
