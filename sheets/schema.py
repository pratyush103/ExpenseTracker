"""Canonical 9-tab Google Sheets schema, formulas, locked chart palette, and protection spec.

Designed for a 3-member family business (p1=Pratyush, p2=Utkarsh, p3=Dipashri, plus Shared)
focused on Indian year-end taxation (Financial Year Apr-Mar) and GST rollup.
"""

from __future__ import annotations

from dataclasses import dataclass

SHEET_NAMES: tuple[str, ...] = (
    "01_Raw_Events",
    "02_Extracted_Items",
    "03_Staging_Reconciled",
    "04_Final_Ledger",
    "05_Pending_Review",
    "06_Accounts",
    "07_Categories_And_Rules",
    "08_Dashboard_Summary",
    "09_Audit_And_Sync_Log",
)

# Tabs locked to Service Account write-only to prevent #REF! spill breakage.
PROTECTED_TABS: tuple[str, ...] = (
    "01_Raw_Events",
    "02_Extracted_Items",
    "03_Staging_Reconciled",
    "04_Final_Ledger",
    "05_Pending_Review",
    "08_Dashboard_Summary",
    "09_Audit_And_Sync_Log",
)

MEMBERS: dict[str, str] = {
    "p1": "Pratyush",
    "p2": "Utkarsh",
    "p3": "Dipashri",
    "shared": "Shared",
}

# Locked semantic chart color tokens (EGM Table 5.1) — never derived from wallpaper hue.
CATEGORY_COLORS: dict[str, dict[str, str]] = {
    "cat_blue": {
        "category_name": "Transport / Cab / Toll / Metro",
        "light_hex": "#1E6091",
        "dark_hex": "#64B5F6",
    },
    "cat_coral": {
        "category_name": "Dining & Food",
        "light_hex": "#C85A32",
        "dark_hex": "#FF8A65",
    },
    "cat_emerald": {
        "category_name": "Groceries & Essentials",
        "light_hex": "#2D7D5F",
        "dark_hex": "#66BB9A",
    },
    "cat_indigo": {
        "category_name": "Utilities & Bills",
        "light_hex": "#4C56A8",
        "dark_hex": "#9FA8DA",
    },
    "cat_plum": {
        "category_name": "Shopping & Lifestyle",
        "light_hex": "#8E4585",
        "dark_hex": "#CE93D8",
    },
    "cat_teal": {
        "category_name": "Health & Pharmacy",
        "light_hex": "#00796B",
        "dark_hex": "#4DB6AC",
    },
    "cat_ochre": {
        "category_name": "Lodging",
        "light_hex": "#B27A00",
        "dark_hex": "#FFD54F",
    },
    "cat_slate": {
        "category_name": "Misc / Uncategorized",
        "light_hex": "#5C6B73",
        "dark_hex": "#B0BEC5",
    },
}

MEMBER_COLORS: dict[str, dict[str, str]] = {
    "p1": {"display_name": "Pratyush", "light_hex": "#2B6CB0", "dark_hex": "#7FB3F0"},
    "p2": {"display_name": "Utkarsh", "light_hex": "#B83280", "dark_hex": "#F08BC4"},
    "p3": {"display_name": "Dipashri", "light_hex": "#6B46C1", "dark_hex": "#B794F4"},
    "shared": {"display_name": "Shared", "light_hex": "#2F855A", "dark_hex": "#68D391"},
}

TAB_HEADERS: dict[str, list[str]] = {
    "01_Raw_Events": [
        "raw_event_id",
        "received_at_ist",
        "source_channel",
        "logged_by",
        "payload_sha256",
        "sender_or_origin",
        "raw_text",
        "drive_file_id",
        "drive_file_url",
        "parse_tier",
        "status",
        "retry_count",
        "error_message",
    ],
    "02_Extracted_Items": [
        "item_id",
        "raw_event_id",
        "tx_datetime_ist",
        "merchant_raw",
        "merchant_canonical",
        "category",
        "amount_subtotal",
        "tax_amount",
        "optional_charge_amount",
        "amount_gross",
        "amount_net",
        "payment_mode",
        "account_id",
        "payer",
        "order_or_bill_id",
        "ticket_or_ref_nos",
        "tx_type",
        "is_reimbursable",
        "notes",
        "confidence",
    ],
    "03_Staging_Reconciled": [
        "tx_id",
        "tx_datetime_ist",
        "indian_fy",
        "month_key",
        "merchant_canonical",
        "category",
        "amount_subtotal",
        "tax_amount",
        "optional_charge_amount",
        "amount_gross",
        "amount_net",
        "tx_type",
        "payment_mode",
        "account_id",
        "payer",
        "logged_by",
        "order_or_bill_id",
        "ticket_or_ref_nos",
        "drive_file_url",
        "is_reimbursable",
        "include_in_spend",
        "split_group_id",
        "status",
        "clarification_reason",
        "is_locked_by_user",
        "merged_raw_event_ids",
        "notes",
        "updated_at_ist",
    ],
    "04_Final_Ledger": [
        "tx_id",
        "tx_datetime_ist",
        "indian_fy",
        "month_key",
        "merchant_canonical",
        "category",
        "amount_subtotal",
        "tax_amount",
        "signed_amount_net",
        "tx_type",
        "payment_mode",
        "account_id",
        "payer",
        "order_or_bill_id",
        "drive_file_url",
        "notes",
    ],
    "05_Pending_Review": [
        "tx_id",
        "tx_datetime_ist",
        "merchant_canonical",
        "category",
        "amount_gross",
        "amount_net",
        "payment_mode",
        "account_id",
        "payer",
        "status",
        "clarification_reason",
        "drive_file_url",
        "updated_at_ist",
    ],
    "06_Accounts": [
        "account_id",
        "display_name",
        "owner",
        "payment_mode",
        "bank_or_issuer",
        "last4",
        "dlt_senders",
        "match_tokens",
        "is_active",
        "priority_rank",
    ],
    "07_Categories_And_Rules": [
        "category_id",
        "category_name",
        "color_key",
        "light_hex",
        "dark_hex",
        "merchant_keywords",
        "default_gst_rate",
    ],
    "08_Dashboard_Summary": [
        "metric_group",
        "label",
        "subtotal_inr",
        "gst_tax_inr",
        "net_spend_inr",
        "tx_count",
        "notes",
    ],
    "09_Audit_And_Sync_Log": [
        "log_id",
        "timestamp_ist",
        "component",
        "action",
        "raw_event_id",
        "tx_id",
        "gemini_tokens_in",
        "gemini_tokens_out",
        "est_cost_usd",
        "dedup_outcome",
        "status",
        "details",
    ],
}

# Cell A2 live formulas for projection tabs (INDIRECT prevents row-insert formula shifting).
FINAL_LEDGER_FORMULA = (
    '=IFERROR(LET(d,FILTER(INDIRECT("\'03_Staging_Reconciled\'!A2:AB"),'
    '(INDIRECT("\'03_Staging_Reconciled\'!W2:W")="CONFIRMED")*'
    '(INDIRECT("\'03_Staging_Reconciled\'!U2:U")=TRUE)),'
    'HSTACK(INDEX(d,,1),INDEX(d,,2),INDEX(d,,3),INDEX(d,,4),'
    'INDEX(d,,5),INDEX(d,,6),INDEX(d,,7),INDEX(d,,8),'
    'IF(INDEX(d,,12)="REFUND",-INDEX(d,,11),INDEX(d,,11)),'
    'INDEX(d,,12),INDEX(d,,13),INDEX(d,,14),INDEX(d,,15),'
    'INDEX(d,,17),INDEX(d,,19),INDEX(d,,27))),"")'
)

PENDING_REVIEW_FORMULA = (
    '=IFERROR(LET(d,FILTER(INDIRECT("\'03_Staging_Reconciled\'!A2:AB"),'
    '((INDIRECT("\'03_Staging_Reconciled\'!W2:W")="PENDING_CLARIFICATION")+'
    '(INDIRECT("\'03_Staging_Reconciled\'!W2:W")="POSSIBLE_DUP_REVIEW")+'
    '(INDIRECT("\'03_Staging_Reconciled\'!W2:W")="FAILED_MANUAL"))>0),'
    'HSTACK(INDEX(d,,1),INDEX(d,,2),INDEX(d,,5),INDEX(d,,6),'
    'INDEX(d,,10),INDEX(d,,11),INDEX(d,,13),INDEX(d,,14),'
    'INDEX(d,,15),INDEX(d,,23),INDEX(d,,24),INDEX(d,,19),INDEX(d,,28))),"")'
)


@dataclass(frozen=True)
class DashboardRow:
    metric_group: str
    label: str
    subtotal_formula: str
    tax_formula: str
    net_formula: str
    count_formula: str
    notes: str = ""


def build_dashboard_rows() -> list[list[str]]:
    """Build business-taxation dashboard formulas (no who-owes-whom settlement)."""
    rows: list[list[str]] = [
        [
            "TOTAL",
            "Total Business Spend (All Confirmed)",
            "=IFERROR(SUM('04_Final_Ledger'!G2:G),0)",
            "=IFERROR(SUM('04_Final_Ledger'!H2:H),0)",
            "=IFERROR(SUM('04_Final_Ledger'!I2:I),0)",
            "=IFERROR(COUNTA('04_Final_Ledger'!A2:A),0)",
            "Refunds negated; internal transfers excluded",
        ],
        [
            "PENDING",
            "Items Pending Review",
            "",
            "",
            "=IFERROR(SUM('05_Pending_Review'!F2:F),0)",
            "=IFERROR(COUNTA('05_Pending_Review'!A2:A),0)",
            "Action queue (05_Pending_Review)",
        ],
    ]

    for member_id, member_name in MEMBERS.items():
        rows.append(
            [
                "MEMBER",
                f"{member_name} ({member_id})",
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!G2:G,\'04_Final_Ledger\'!M2:M,"{member_id}"),0)',
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!H2:H,\'04_Final_Ledger\'!M2:M,"{member_id}"),0)',
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!I2:I,\'04_Final_Ledger\'!M2:M,"{member_id}"),0)',
                f'=IFERROR(COUNTIFS(\'04_Final_Ledger\'!M2:M,"{member_id}"),0)',
                "Business spend attributed to member",
            ]
        )

    for color_key, meta in CATEGORY_COLORS.items():
        cat = meta["category_name"]
        rows.append(
            [
                "CATEGORY",
                cat,
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!G2:G,\'04_Final_Ledger\'!F2:F,"{cat}"),0)',
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!H2:H,\'04_Final_Ledger\'!F2:F,"{cat}"),0)',
                f'=IFERROR(SUMIFS(\'04_Final_Ledger\'!I2:I,\'04_Final_Ledger\'!F2:F,"{cat}"),0)',
                f'=IFERROR(COUNTIFS(\'04_Final_Ledger\'!F2:F,"{cat}"),0)',
                f"color_key={color_key}",
            ]
        )

    # Ops Health Strip
    rows.extend(
        [
            [
                "HEALTH",
                "Total Raw Events",
                "",
                "",
                "",
                '=IFERROR(COUNTA(INDIRECT("\'01_Raw_Events\'!A2:A")),0)',
                "Immutable log (min 365d retention)",
            ],
            [
                "HEALTH",
                "Failed Extractions",
                "",
                "",
                "",
                '=IFERROR(COUNTIFS(INDIRECT("\'01_Raw_Events\'!K2:K"),"FAILED"),0)',
                "Retried automatically up to 3x",
            ],
            [
                "HEALTH",
                "Estimated Gemini Cost (USD)",
                "",
                "",
                '=IFERROR(SUM(INDIRECT("\'09_Audit_And_Sync_Log\'!I2:I")),0)',
                '=IFERROR(COUNTA(INDIRECT("\'09_Audit_And_Sync_Log\'!A2:A")),0)',
                "Absorbed by AI Pro credits",
            ],
        ]
    )

    return rows
