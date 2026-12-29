# Family Business Expense Tracker

Tax-ready business expense tracking system for a 3-member family business (`p1` **Pratyush**, `p2` **Utkarsh**, `p3` **Dipashri** + **Shared** pool), designed to run on Android business phones with **zero net out-of-pocket cloud spend** (GCP free tiers + Google AI Pro developer credits).

> **Note:** This is a **public repository** containing zero personal secrets, bank last-4 digits, Google Sheet IDs, Drive folder IDs, or signing keys. All real configuration lives in GCP Secret Manager, a private Google Sheet, and gitignored local files.

## Architecture

```mermaid
flowchart LR
    subgraph Android["Android Client (Kotlin + Compose M3)"]
        SMS["SMS_RECEIVED + Local DLT Privacy Filter"]
        NLS["Optional NotificationListener (sub-₹500)"]
        SHARE["Share Sheet Overlay (Images / PDFs / Notes)"]
        UI["Pending / Activity / Locked Charts / Quick Cash / OTA"]
        WM["Room Offline Queue + WorkManager"]
        SMS --> WM
        NLS --> WM
        SHARE --> WM
        UI --> WM
    end

    subgraph GCP["Google Cloud (asia-south1, Mumbai)"]
        API["Cloud Run Service: expense-api (FastAPI)"]
        REC["Cloud Run Job: expense-reconciler-job"]
        GMAIL["Cloud Run Job: expense-gmail-poller-job"]
        SCHED["Cloud Scheduler (<= 3 jobs)"]
        SM["Secret Manager (<= 6 versions)"]
        GEM["Gemini 3.5 Flash-Lite (google-genai)"]
        SCHED --> REC
        SCHED --> GMAIL
        API --> SM
        API --> GEM
        REC --> SM
        GMAIL --> SM
    end

    subgraph Workspace["Google Workspace (Private Family Storage)"]
        DRIVE["Private Drive Folder (Receipt Images & PDFs)"]
        SHEET["9-Tab Google Sheet (01..09)"]
    end

    WM -->|"HTTPS + Per-Device Bearer Token"| API
    API --> DRIVE
    API --> SHEET
    REC --> SHEET
    GMAIL --> SHEET
```

## Key Design Decisions

- **3 Business Members:** `p1` = Pratyush, `p2` = Utkarsh, `p3` = Dipashri (plus `Shared` business pool).
- **Taxation-First Model:** Installed exclusively on business phones receiving business expense alerts. No personal-vs-business split and no "who owes whom" settlement view. `08_Dashboard_Summary` and `/api/summary` focus on:
  - Total Business Spend
  - Monthly & Indian Financial Year (**Apr–Mar**) Category Breakdown
  - GST/Tax Rollup (`amount_subtotal`, `tax_amount`, `amount_net`)
  - Per-Member Spend Breakdown (`p1`, `p2`, `p3`, `Shared`)
- **Audit-Grade SMS Retention:** `RAW_SMS_RETENTION_DAYS` defaults to **400 days** with a hard floor of **`>= 365` days** so raw transactional SMS evidence stays available for Indian year-end tax filing.
- **Privacy by Construction:** Android's `SmsPrivacyFilter` drops OTPs, MPINs, promotional texts, and 10-digit personal numbers strictly on-device before database write or network upload.
- **Locked Semantic Chart Palette:** Material You dynamic colors adapt UI chrome/surfaces, while financial status badges and chart series (`cat_blue`..`cat_slate` + `p1`/`p2`/`p3`/`Shared`) are strictly locked to high-contrast Light/Dark hex tokens independent of wallpaper hue.
- **FinOps Guardrails (`asia-south1`):**
  - Single slim Python 3.12 container image shared across `expense-api`, `expense-reconciler-job`, and `expense-gmail-poller-job`
  - Artifact Registry cleanup policy keeps max **2** recent versions (`< 0.5 GiB`)
  - `min-instances=0`, `max-instances=2`, `512Mi` RAM, `1 vCPU`
  - Cloud Scheduler jobs `<= 3`, Secret Manager active versions `<= 6`

## Repository Structure

| Path | Description |
| --- | --- |
| `backend/` | FastAPI service, Tier-1 Indian DLT SMS parser, Tier-2 Gemini 3.5 Flash-Lite extractor, 3-tier reconciliation engine, Reconciler & Gmail Poller Cloud Run Jobs, Golden Sample `pytest` suite |
| `sheets/` | Exact 9-tab Google Sheet schema, formulas, locked colors, protected ranges, sanitized `seed_example.json`, and idempotent `provision_workbook.py` |
| `infra/` | Declarative Cloud Run Service & Job YAML specs, Artifact Registry cleanup policy, `.env.example`, and `DEPLOY.md` runbook |
| `android/` | Native Kotlin + Jetpack Compose Material 3 app (SMS privacy gate, Share Sheet overlay, translucent Account Picker, locked-color charts, Quick Cash FAB, OTA updater) |
| `.github/workflows/ci.yml` | CI running backend `ruff` + `pytest` and Android `testDebugUnitTest` + `assembleDebug` |

## Local Development & Verification

### Backend (`uv` + Python 3.12+)

```bash
cd backend
uv sync --dev
uv run ruff check .
uv run pytest -v
```

### Android (JDK 21 Required)

Set `JAVA_HOME` to JDK 21 (AGP requires JDK 17/21, not JDK 27):

```powershell
$env:JAVA_HOME = "C:\Program Files\Eclipse Adoptium\jdk-21.0.13.10002-hotspot"
$env:PATH = "$env:JAVA_HOME\bin;$env:PATH"
cd android
.\gradlew.bat testDebugUnitTest assembleDebug assembleRelease
```

Copy `infra/.env.example` or configure API URL + per-device Bearer token in the app's **Settings** screen (stored in `EncryptedSharedPreferences`). For local signed release builds, create an untracked `android/keystore.properties` referencing a local `.keystore` file.

## Google Sheets Provisioning & GCP Deployment

1. See [`infra/DEPLOY.md`](infra/DEPLOY.md) for Cloud Run, Artifact Registry, Secret Manager, and Cloud Scheduler onboarding (including mandatory `gcloud help <leaf_command>` validation before executing live commands).
2. Run `sheets/provision_workbook.py` with your private seed file (copied from `sheets/seed_example.json`) to create the protected 9-tab workbook.

## Samsung One UI Sideload & Onboarding

When installing the APK directly on Samsung Galaxy devices (e.g., Galaxy S26 FE, One UI):
1. Temporarily pause **Settings → Security and privacy → Auto Blocker** during initial APK install (or allow the trusted source for OTA installs), then re-enable Auto Blocker afterward.
2. Open **Settings → Apps → Expense Tracker → ⋮ → Allow restricted settings** so optional Notification Access (sub-₹500 UPI/bank alerts) can be enabled if desired.
3. Grant **SMS** and **Notifications** permissions; keep battery optimization set to **Unrestricted** or default **Optimized** (the app uses exempt `SMS_RECEIVED` + `WorkManager`, with no persistent background socket).
4. Ahead of Google's 2027 Android Developer Verification rollout, register the package name under a free **Limited Distribution Account** (up to 50 authorized devices).
