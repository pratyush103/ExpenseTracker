"""Idempotent 9-tab Google Sheets workbook & Drive folder provisioner.

Usage:
    python sheets/provision_workbook.py --seed sheets/seed_private.json \
        --service-account-email expense-runner-sa@YOUR_PROJECT.iam.gserviceaccount.com

Uses Application Default Credentials (ADC). Never export or commit JSON SA keys.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from schema import (
    FINAL_LEDGER_FORMULA,
    PENDING_REVIEW_FORMULA,
    PROTECTED_TABS,
    SHEET_NAMES,
    TAB_HEADERS,
    build_dashboard_rows,
)


def _load_services() -> tuple[Any, Any]:
    import google.auth
    from googleapiclient.discovery import build

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive.file",
    ]
    creds, _ = google.auth.default(scopes=scopes)
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    return sheets, drive


def provision(
    title: str,
    seed_path: Path,
    spreadsheet_id: str | None,
    service_account_email: str | None,
    drive_folder_name: str,
) -> dict[str, str]:
    sheets, drive = _load_services()
    seed = json.loads(seed_path.read_text(encoding="utf-8"))

    if not spreadsheet_id:
        created = (
            sheets.spreadsheets()
            .create(
                body={
                    "properties": {"title": title, "locale": "en_IN", "timeZone": "Asia/Kolkata"},
                    "sheets": [{"properties": {"title": name}} for name in SHEET_NAMES],
                }
            )
            .execute()
        )
        spreadsheet_id = created["spreadsheetId"]
        sheet_id_map = {
            s["properties"]["title"]: s["properties"]["sheetId"] for s in created["sheets"]
        }
    else:
        meta = sheets.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        sheet_id_map = {
            s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]
        }
        missing = [name for name in SHEET_NAMES if name not in sheet_id_map]
        if missing:
            resp = (
                sheets.spreadsheets()
                .batchUpdate(
                    spreadsheetId=spreadsheet_id,
                    body={"requests": [{"addSheet": {"properties": {"title": m}}} for m in missing]},
                )
                .execute()
            )
            for reply in resp["replies"]:
                props = reply["addSheet"]["properties"]
                sheet_id_map[props["title"]] = props["sheetId"]

    # 1. Write headers across all 9 tabs.
    value_data: list[dict[str, Any]] = [
        {"range": f"'{name}'!A1", "values": [TAB_HEADERS[name]]} for name in SHEET_NAMES
    ]

    # 2. Write live projection formulas.
    value_data.append({"range": "'04_Final_Ledger'!A2", "values": [[FINAL_LEDGER_FORMULA]]})
    value_data.append({"range": "'05_Pending_Review'!A2", "values": [[PENDING_REVIEW_FORMULA]]})
    value_data.append({"range": "'08_Dashboard_Summary'!A2", "values": build_dashboard_rows()})

    # 3. Seed 06_Accounts and 07_Categories_And_Rules.
    account_rows = [
        [
            a["account_id"],
            a["display_name"],
            a["owner"],
            a["payment_mode"],
            a["bank_or_issuer"],
            a["last4"],
            a["dlt_senders"],
            a["match_tokens"],
            a["is_active"],
            a["priority_rank"],
        ]
        for a in seed["accounts"]
    ]
    category_rows = [
        [
            c["category_id"],
            c["category_name"],
            c["color_key"],
            c["light_hex"],
            c["dark_hex"],
            c["merchant_keywords"],
            c["default_gst_rate"],
        ]
        for c in seed["categories"]
    ]
    value_data.append({"range": "'06_Accounts'!A2", "values": account_rows})
    value_data.append({"range": "'07_Categories_And_Rules'!A2", "values": category_rows})

    sheets.spreadsheets().values().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": value_data},
    ).execute()

    # 4. Freeze header rows & protect system tabs (SA-only write where email is provided).
    requests: list[dict[str, Any]] = []
    for name, sid in sheet_id_map.items():
        if name not in SHEET_NAMES:
            continue
        requests.append(
            {
                "updateSheetProperties": {
                    "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1}},
                    "fields": "gridProperties.frozenRowCount",
                }
            }
        )
        if name in PROTECTED_TABS:
            editors = {"users": [service_account_email]} if service_account_email else {}
            requests.append(
                {
                    "addProtectedRange": {
                        "protectedRange": {
                            "range": {"sheetId": sid},
                            "description": f"System-managed tab {name} (edit via APK)",
                            "warningOnly": service_account_email is None,
                            "editors": editors,
                        }
                    }
                }
            )
    sheets.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": requests},
    ).execute()

    # 5. Create private Drive archive folder for receipts/PDFs.
    folder = (
        drive.files()
        .create(
            body={
                "name": drive_folder_name,
                "mimeType": "application/vnd.google-apps.folder",
            },
            fields="id",
        )
        .execute()
    )
    folder_id = folder["id"]

    if service_account_email:
        for file_id in (spreadsheet_id, folder_id):
            drive.permissions().create(
                fileId=file_id,
                body={
                    "type": "user",
                    "role": "writer",
                    "emailAddress": service_account_email,
                },
                sendNotificationEmail=False,
            ).execute()

    return {
        "spreadsheet_id": spreadsheet_id,
        "spreadsheet_url": f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit",
        "drive_folder_id": folder_id,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision the 9-tab Family Business Expense Sheet.")
    parser.add_argument("--title", default="Family Business Expense Tracker (FY Ledger)")
    parser.add_argument("--seed", type=Path, default=Path("sheets/seed_example.json"))
    parser.add_argument("--spreadsheet-id", default=None)
    parser.add_argument("--service-account-email", default=None)
    parser.add_argument("--drive-folder-name", default="Family Expense Tracker Receipts")
    args = parser.parse_args()

    result = provision(
        title=args.title,
        seed_path=args.seed,
        spreadsheet_id=args.spreadsheet_id,
        service_account_email=args.service_account_email,
        drive_folder_name=args.drive_folder_name,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
