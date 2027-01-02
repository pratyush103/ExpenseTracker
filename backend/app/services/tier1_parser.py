"""Tier-1 deterministic Indian bank/UPI/FASTag/card SMS parser and account matcher."""

from __future__ import annotations

import re

from app.logging_utils import format_ist
from app.models.schemas import (
    AccountRecord,
    CategoryRecord,
    ExtractedExpenseItem,
    PaymentMode,
    RankedAccountSuggestion,
    TxType,
)

# OCR ambiguity normalization helper (e.g., FASTag tag ending 2CA0 <-> 2CAO).
_OCR_ALNUM_MAP = str.maketrans({"0": "o", "1": "i"})

_AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)

_FASTAG_DEBIT_RE = re.compile(
    r"(?:deducted|debited|paid|charged)\s*(?:for)?\s*(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    r"|(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:has been\s*)?(?:deducted|debited)",
    re.IGNORECASE,
)

_FASTAG_PLAZA_RE = re.compile(
    r"(?:at|@)\s+([A-Za-z0-9 &\-/]+?)(?:\s+on\s|\s+dated|\s+bal|\s+avl|\.|$)",
    re.IGNORECASE,
)

_MERCHANT_AT_RE = re.compile(
    r"(?:at|to|towards|on|info:?\s*)\s+([A-Za-z0-9][A-Za-z0-9 &.\-/']{1,45}?)"
    r"(?:\s+thru\b|\s+via\b|\s+on\s|\s+ref\b|\s+upi\b|\s+avl\b|\s+bal\b|\s+if not|\.|\(|$)",
    re.IGNORECASE,
)

_IGNORE_IF_PAID_RE = re.compile(
    r"\b(?:pls\.?|please\s+)?ignore\s+if\s+(?:already\s+)?paid\b.*",
    re.IGNORECASE,
)

_FUTURE_REFUND_RE = re.compile(
    r"\b(?:if\s+(?:your\s+account\s+has\s+been\s+)?debited.*|will\s+be\s+(?:refunded|reversed).*)",
    re.IGNORECASE,
)

_IT_REFUND_CREDIT_RE = re.compile(
    r"\bit\s+refund\b.*\bcredited\b",
    re.IGNORECASE,
)

_DATE_ON_TOKEN_RE = re.compile(
    r"\bon\s+\d{1,2}[-/][A-Za-z0-9]{2,3}[-/]\d{2,4}\b",
    re.IGNORECASE,
)

_BILL_PAID_RE = re.compile(
    r"bill\s+paid!\s*([A-Za-z0-9][A-Za-z0-9 &.\-/]{1,40}?)\s+bill\b",
    re.IGNORECASE,
)

_CARD_SPEND_AT_RE = re.compile(
    r"spent\s+on\s+(?:your\s+)?[^.]{0,50}?card[^.]{0,25}?\bat\s+([A-Za-z0-9][A-Za-z0-9 &.\-/']{1,45}?)(?:\s+on\s+\d|\s+ref\b|\.|$)",
    re.IGNORECASE,
)

_HDFC_INFO_RE = re.compile(
    r"\binfo:\s*([^.]+?)(?:\.\s*avl\b|\s+avl\b|$)",
    re.IGNORECASE,
)

_ICICI_INFO_RE = re.compile(
    r"\binfo([A-Za-z][A-Za-z0-9*.\-/ ]{1,40}?)(?:\.\s*avl\b|\s+avl\b|\.\s*to\s+dispute|$)",
    re.IGNORECASE,
)

_HDFC_ONLINE_RE = re.compile(
    r"\bfor\s+(money\s+transfer|neft\s+t(?:ransaction|xn)|rtgs\s+t(?:ransaction|xn)|imps\s+t(?:ransaction|xn))\s+via\s+hdfc\b",
    re.IGNORECASE,
)

_TRANSFERRED_TO_RE = re.compile(
    r"-?\s*transfer(?:red)?\s+to\s+([A-Za-z0-9][A-Za-z0-9 &.\-/']{1,45}?)"
    r"(?:\.\s|\s+avl\b|\s+bal\b|\s+ref\b|$)",
    re.IGNORECASE,
)

_YESBANK_PREPAID_RE = re.compile(
    r"yes\s*bank\s+prepaid\s+card\s+on\s+([A-Za-z0-9 &\-/]+?)(?:\s+bal:|\s+avl|\.|$)",
    re.IGNORECASE,
)

_INCOMING_CREDIT_RE = re.compile(
    r"\b(?:credited|received\s+(?:rs\.?|inr|₹)|deposited)\b",
    re.IGNORECASE,
)

_FUTURE_DEBIT_RE = re.compile(
    r"\b(?:will\s+be|scheduled\s+to\s+be|to\s+be|likely\s+to\s+be)\s+(?:debited|deducted|charged)\b",
    re.IGNORECASE,
)

_MANDATE_OR_COLLECT_RE = re.compile(
    r"\b(?:upi[\s\-]*mandate|e[\s\-]*mandate|auto[\s\-]*pay\s+mandate|standing\s+instruction|"
    r"collect\s+request|mandate\s+(?:has\s+been\s+|is\s+|successfully\s+)?(?:created|registered|modified|"
    r"revoked|cancelled|paused|updated|deleted|request)|login\s+into.{0,40}to\s+authorize|"
    r"approve\s+(?:the\s+)?(?:mandate|collect|request))\b",
    re.IGNORECASE,
)

_PRE_DEBIT_NOTICE_RE = re.compile(
    r"\b(?:pre[\s\-]*debit\s+notification|will\s+be\s+debited|scheduled\s+to\s+be\s+debited|"
    r"upcoming\s+(?:auto[\s\-]*debit|emi|mandate|si))\b",
    re.IGNORECASE,
)

_PAYMENT_DECLINED_RE = re.compile(
    r"\b(?:(?:txn|transaction|payment)\s+(?:has\s+)?(?:failed|declined|unsuccessful)|"
    r"(?:was|is|has\s+been)\s+(?:unsuccessful|failed|declined)|"
    r"(?:payment|txn|transaction).{0,80}\b(?:failed|declined|unsuccessful)|"
    r"declined\s+due\s+to|insufficient\s+(?:balance|funds)|could\s+not\s+be\s+processed)\b",
    re.IGNORECASE,
)

_STATEMENT_OR_DUE_RE = re.compile(
    r"\b(?:(?:total|minimum|min\.?)\s+(?:amount\s+)?due|statement\s+(?:has\s+been\s+)?(?:generated|is\s+ready)|"
    r"bill\s+is\s+due|payment\s+due\s+date|new\s+bill\s+alert|pay\s+now!?|last\s+day\s+to\s+pay|"
    r"amount\s+payable\s+is|\bis\s+due\s+on\b|\bdue\s+by\b|"
    r"outstanding\s+of\s+(?:rs\.?|inr|₹).{0,60}\bis\s+due\b)",
    re.IGNORECASE,
)

_LAST4_RE = re.compile(
    r"(?:a/c|acct?|account|card|xx+|ending(?:\s+with)?)\s*[\-*xX0-9]*?([A-Za-z0-9]{4})\b",
    re.IGNORECASE,
)

_NUMERIC_LAST4_RE = re.compile(
    r"(?:a/c|acct?|account|card|xx+|ending(?:\s+with)?)\s*[\-*xX0-9]*?([0-9]{4})\b",
    re.IGNORECASE,
)

# Ordered list of (tokens_to_match_upper_or_lower, bank_slug, bank_display_name).
# Checked against extracted TRAI DLT core first, then full sender + message text.
_BANK_ISSUERS: list[tuple[tuple[str, ...], str, str]] = [
    (("yesbnk", "yes bank"), "yesbank", "YES BANK"),
    (("pnbsms", "-pnb", "punjab national"), "pnb", "PNB"),
    (("irsms", "rwallet", "indian railway"), "rwallet", "Indian Railways RWallet"),
    (("hdfcbk", "hdfcbn", "hdfc"), "hdfc", "HDFC Bank"),
    (("icicib", "icicit", "icici"), "icici", "ICICI Bank"),
    (
        ("sbibnk", "sbiupi", "sbicrd", "sbiinb", "cbssbi", "sbiyno", "sbiyono", "sbiips", "sbi card", "state bank", "-sbi"),
        "sbi",
        "SBI",
    ),
    (("axisbk", "axis bank"), "axis", "Axis Bank"),
    (("kotakb", "kmbl", "kotak"), "kotak", "Kotak Bank"),
    (("idfcfb", "idfcft", "idfc"), "idfc", "IDFC FIRST"),
    (("indusb", "indusind"), "indusind", "IndusInd Bank"),
    (("bobtxn", "bobsms", "baroda", "bank of baroda"), "bob", "Bank of Baroda"),
    (("canbnk", "cnrb", "canara"), "canara", "Canara Bank"),
    (("unionb", "ubin", "union bank"), "union", "Union Bank"),
    (("idbibk", "idbi"), "idbi", "IDBI Bank"),
    (("fedbnk", "federal bank"), "federal", "Federal Bank"),
    (("rblbnk", "rbl bank"), "rbl", "RBL Bank"),
    (("aubank", "au small"), "au", "AU Bank"),
    (("paytmb", "paytm"), "paytm", "Paytm"),
    (("amexin", "american express", "amex"), "amex", "Amex"),
    (("scbank", "standard chartered"), "sc", "Standard Chartered"),
    (("hsbcin", "hsbc"), "hsbc", "HSBC"),
    (("citibk", "citi"), "citi", "Citi"),
    (("mahabk", "bank of maharashtra"), "mahabank", "Bank of Maharashtra"),
    (("boiind", "bank of india"), "boi", "Bank of India"),
    (("iobchn", "indian overseas"), "iob", "IOB"),
    (("centbk", "central bank"), "cbi", "Central Bank"),
    (("indbnk", "indian bank"), "indianbank", "Indian Bank"),
    (("airtel", "airtel payments"), "airtelpay", "Airtel Payments Bank"),
    (("jiopay", "jio payments"), "jiopay", "Jio Payments Bank"),
    (("amzpay", "amazon pay"), "amazonpay", "Amazon Pay"),
    (("slicec", "slice"), "slice", "Slice"),
    (("onecard",), "onecard", "OneCard"),
]

_MODE_SLUG_MAP: dict[PaymentMode, str] = {
    PaymentMode.UPI: "upi",
    PaymentMode.CREDIT_CARD: "cc",
    PaymentMode.DEBIT_CARD: "dc",
    PaymentMode.WALLET: "wallet",
    PaymentMode.NETBANKING: "bank",
    PaymentMode.FASTAG: "fastag",
    PaymentMode.CASH: "cash",
}

_MODE_LABEL_MAP: dict[PaymentMode, str] = {
    PaymentMode.UPI: "UPI",
    PaymentMode.CREDIT_CARD: "Credit Card",
    PaymentMode.DEBIT_CARD: "Debit Card",
    PaymentMode.WALLET: "Wallet",
    PaymentMode.NETBANKING: "Account",
    PaymentMode.FASTAG: "FASTag",
    PaymentMode.CASH: "Cash",
}

_VEHICLE_RE = re.compile(r"\b([A-Z]{2}\d{2}[A-Z]{1,2}\d{4})\b", re.IGNORECASE)

_DATETIME_RE = re.compile(r"(\d{2})[-/](\d{2})[-/](\d{2,4})(?:\s+(\d{2}):(\d{2})(?::(\d{2}))?)?")

_ISO_DATETIME_RE = re.compile(
    r"\b(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?\b"
)

_SECURITY_DISCLAIMER_RE = re.compile(
    r"(?:\bnot\s+(?:u|you)\s*\?|\btrxn\.?\s*not\s+done\s+by\s+you\??|"
    r"\bif\s+not\s+(?:done\s+by\s+)?you|\bto\s+dispute\s+call\b|"
    r"\bcall\s+us\s+on\s+\d+|\bfwd\s+this\s+sms|\bto\s+block\s+upi|"
    r"\bsms\s+block\b|\breport\s+at\s+https?://).*$",
    re.IGNORECASE,
)

_BUILTIN_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Transport / Cab / Toll / Metro",
        (
            "paytm travel",
            "travel",
            "irctc",
            "redbus",
            "goibibo",
            "makemytrip",
            "yatra",
            "cleartrip",
            "indigo",
            "air india",
            "vistara",
            "akasa",
            "flight",
            "airlines",
            "metro",
            "uber",
            "ola",
            "rapido",
            "fastag",
            "toll",
            "rwallet",
            "best ypp",
            "fuel",
            "petrol",
            "diesel",
        ),
    ),
    (
        "Lodging",
        (
            "hotel",
            "lodging",
            "oyo",
            "airbnb",
            "marriott",
            "taj",
            "hyatt",
            "hilton",
            "radisson",
            "resort",
            "homestay",
            "hostel",
            "guest house",
        ),
    ),
    (
        "Dining & Food",
        (
            "caterer",
            "mcdonald",
            "mc donald",
            "taco bell",
            "kfc",
            "domino",
            "pizza",
            "burger",
            "bakery",
            "sweet",
            "biryani",
            "coffee",
            "starbucks",
            "subway",
            "canteen",
            "snacks",
            "zomato",
            "swiggy",
            "restaurant",
            "cafe",
            "chai",
            "foodies",
            "fast food",
            "fast f",
        ),
    ),
    (
        "Groceries & Essentials",
        (
            "supermarket",
            "super market",
            "shree dev super",
            "instant retail",
            "dmart",
            "blinkit",
            "zepto",
            "bigbasket",
            "instamart",
            "kirana",
            "grocery",
            "dairy",
            "provision",
            "general store",
            "mart",
        ),
    ),
    (
        "Utilities & Bills",
        (
            "google play",
            "google cloud",
            "bank charges",
            "netflix",
            "spotify",
            "youtube",
            "electricity",
            "broadband",
            "airtel",
            "jio",
            "recharge",
            "billdesk",
            "bbps",
            "gas",
            "water",
            "rent",
            "ppf",
        ),
    ),
    (
        "Health & Pharmacy",
        (
            "pharmacy",
            "apollo",
            "medplus",
            "clinic",
            "hospital",
            "medical",
            "medic",
            "chemist",
            "diagnostic",
            "pathology",
        ),
    ),
]

_CC_BILL_PAYMENT_RE = re.compile(
    r"(?:credit\s*card\s*(?:bill\s*)?(?:pay|payment|autopay|auto[\s\-]*pay)|"
    r"sbi\s*card\s*bill\b|"
    r"sbicard[\-\s]*billpay|"
    r"sbic00000natdn|"
    r"payment\s+to\s+sbi\s*cards?|"
    r"\bsi\s+[a-z0-9]+\s+sbi\s*car|"
    r"bill\s+paid!\s*(?:sbic[0-9a-z]*|sbi\s*card|(?:hdfc|icici|axis|kotak|idfc|amex)\s*(?:bank\s*)?credit\s*card)|"
    r"payment\s*(?:of\s*.{0,25})?(?:received|made)\s*(?:towards|for)\s*(?:your\s*)?(?:credit\s*)?card|"
    r"thank\s*you\s*for\s*(?:your\s*)?payment\s*towards\s*(?:credit\s*)?card|"
    r"(?:bill\s*pay|cred\s*club|cred\s*pay).*credit\s*card)",
    re.IGNORECASE,
)

_INVESTMENT_TRANSFER_RE = re.compile(
    r"(?:info:\s*fd\s+through\b|\bfixed\s+deposit\b|\brecurring\s+deposit\b|"
    r"\bbuy\s+rbi\s+bonds?\b|\brbi\s+bonds?\b|infoeba\*ipo\b|\btowards\s+allotment\b|"
    r"\bipo\s+allotment\b|\bmutual\s+fund\b)",
    re.IGNORECASE,
)

_REFUND_RE = re.compile(
    r"\b(?:refund(?:ed)?|reversed|reversal|credited\s+back|cashback\s+refund)\b", re.IGNORECASE
)
_DEBIT_RE = re.compile(
    r"\b(?:debited|spent|deducted|paid|charged|purchase|txn\s+of|sent\s+rs)\b", re.IGNORECASE
)
_BALANCE_CLAUSE_RE = re.compile(
    r"\b(?:avl|avail(?:able)?|curr(?:ent)?|updated|closing)\s*(?:bal(?:ance)?|limit)\b.*",
    re.IGNORECASE,
)


def normalize_ocr_token(value: str) -> str:
    """Normalize O/0 and I/1 OCR ambiguities for robust account/tag token matching."""
    return re.sub(r"[^a-z0-9]", "", value.lower()).translate(_OCR_ALNUM_MAP)


def _clean_amount(raw: str) -> float:
    return round(float(raw.replace(",", "")), 2)


def _extract_datetime_ist(text: str, fallback_ist: str) -> str:
    iso = _ISO_DATETIME_RE.search(text)
    if iso:
        y, mo, d, h, mi, s = iso.groups()
        return f"{y}-{mo}-{d} {h or '00'}:{mi or '00'}:{s or '00'}"
    m = _DATETIME_RE.search(text)
    if m:
        d, mo, y, h, mi, s = m.groups()
        year = f"20{y}" if len(y) == 2 else y
        return f"{year}-{mo}-{d} {h or '00'}:{mi or '00'}:{s or '00'}"
    return fallback_ist


def _extract_primary_amount(text: str) -> float | None:
    # Strip trailing balance clauses first so available balance is never chosen.
    stripped = _BALANCE_CLAUSE_RE.sub("", text)
    if "fastag" in text.lower() or "toll" in text.lower():
        m = _FASTAG_DEBIT_RE.search(stripped)
        if m:
            raw = m.group(1) or m.group(2)
            if raw:
                return _clean_amount(raw)
    amounts = [_clean_amount(m.group(1)) for m in _AMOUNT_RE.finditer(stripped)]
    return amounts[0] if amounts else None


def is_incoming_credit_only(raw_text: str) -> bool:
    """Return True for incoming credits/deposits that are NOT refunds/reversals."""
    text = " ".join(raw_text.strip().split())
    if _IT_REFUND_CREDIT_RE.search(text):
        return True
    cleaned = _IGNORE_IF_PAID_RE.sub("", _FUTURE_REFUND_RE.sub("", text))
    return bool(_INCOMING_CREDIT_RE.search(cleaned)) and not bool(_REFUND_RE.search(cleaned)) and not bool(_DEBIT_RE.search(cleaned))


def classify_non_expense_financial_sms(raw_text: str) -> str | None:
    """Classify non-expense financial notices (mandates, collect requests, pre-debit, declined, due dates).

    Returns a short reason tag when no actual money was debited/spent, or None for real transactions.
    """
    text = " ".join(raw_text.strip().split())
    if not text:
        return None

    # Strip trailing disclaimers so "Ignore if paid" never counts as a debit
    # and "will be refunded" never disguises an unsuccessful bill payment.
    stripped_disclaimers = _IGNORE_IF_PAID_RE.sub("", _FUTURE_REFUND_RE.sub("", text))

    if _PAYMENT_DECLINED_RE.search(text):
        return "PAYMENT_DECLINED"

    has_future_debit = bool(_FUTURE_DEBIT_RE.search(stripped_disclaimers))
    # Remove future-debit phrases before checking whether an executed debit occurred.
    executed_text = _FUTURE_DEBIT_RE.sub("", stripped_disclaimers)
    has_executed_debit = bool(_DEBIT_RE.search(executed_text))

    if _PRE_DEBIT_NOTICE_RE.search(stripped_disclaimers) and (has_future_debit or not has_executed_debit):
        return "PRE_DEBIT_NOTICE"
    if _MANDATE_OR_COLLECT_RE.search(stripped_disclaimers) and not has_executed_debit:
        return "MANDATE_OR_COLLECT"
    if _STATEMENT_OR_DUE_RE.search(stripped_disclaimers) and not has_executed_debit:
        return "STATEMENT_OR_DUE_NOTICE"
    return None


def extract_dlt_core(sender: str) -> str:
    """Strip 2-char telecom prefix and trailing 1-char TRAI category suffix (S/P/T/G).

    Examples: 'VA-YESBNK-S' -> 'YESBNK', 'JX-IRSMSa-S' -> 'IRSMSA', 'VM-IDFCFB' -> 'IDFCFB'.
    """
    norm = sender.upper().strip()
    if not norm:
        return ""
    if "-" in norm:
        parts = [p.strip() for p in norm.split("-") if p.strip()]
        if len(parts) > 1 and len(parts[0]) == 2 and parts[0].isalpha():
            parts = parts[1:]
        if len(parts) > 1 and len(parts[-1]) == 1 and parts[-1].isalpha():
            parts = parts[:-1]
        return "".join(parts)
    return norm


def detect_bank_issuer(sender: str, text: str) -> tuple[str, str] | None:
    """Return (bank_slug, bank_display_name) from TRAI DLT sender or SMS body."""
    core_lower = extract_dlt_core(sender).lower()
    if core_lower:
        for tokens, slug, display in _BANK_ISSUERS:
            if any(tok in core_lower for tok in tokens if "-" not in tok and " " not in tok):
                return slug, display
    haystack = f"{sender} {text}".lower()
    for tokens, slug, display in _BANK_ISSUERS:
        if any(tok in haystack for tok in tokens):
            return slug, display
    return None


def _detect_payment_mode(text: str, sender: str) -> PaymentMode | None:
    lower = f"{sender} {text}".lower()
    if "fastag" in lower or "toll" in lower:
        return PaymentMode.FASTAG
    if "rwallet" in lower or "prepaid card" in lower:
        return PaymentMode.WALLET
    if "upi" in lower or "vpa" in lower or "gpay" in lower or "phonepe" in lower:
        return PaymentMode.UPI
    if "sbicrd" in lower or "credit card" in lower or re.search(r"\bcc\s*xx", lower) or "card ending" in lower or re.search(r"\bcc\b", lower):
        return PaymentMode.CREDIT_CARD
    if "debit card" in lower or "pos " in lower:
        return PaymentMode.DEBIT_CARD
    if "netbanking" in lower or "neft" in lower or "imps" in lower or "rtgs" in lower:
        return PaymentMode.NETBANKING
    if "a/c" in lower or "acct" in lower or "account" in lower or re.search(r"\bacc\b", lower):
        return PaymentMode.UPI if "upi" in lower else PaymentMode.NETBANKING
    if "cash" in lower:
        return PaymentMode.CASH
    if re.search(r"\b(?:debited|spent|deducted|paid|charged|purchase)\b", lower) and detect_bank_issuer(sender, text) is not None:
        return PaymentMode.NETBANKING
    return None


def build_auto_account(
    logged_by: str,
    sender: str,
    text: str,
    payment_mode: PaymentMode | None,
    member_display_name: str | None = None,
) -> AccountRecord | None:
    """Build a deterministic AccountRecord for a verified Indian bank/card/wallet DLT SMS."""
    if payment_mode is None or payment_mode == PaymentMode.CASH:
        return None
    issuer = detect_bank_issuer(sender, text)
    if issuer is None:
        return None
    bank_slug, bank_name = issuer
    mode_slug = _MODE_SLUG_MAP.get(payment_mode, "bank")
    dlt_core = extract_dlt_core(sender)

    last4_match = _NUMERIC_LAST4_RE.search(text)
    last4 = last4_match.group(1) if last4_match else ""

    owner = logged_by.lower().strip() or "shared"
    account_id = f"{owner}_{bank_slug}_{mode_slug}" + (f"_{last4}" if last4 else "")

    lower_text = text.lower()
    if payment_mode == PaymentMode.WALLET and "prepaid" in lower_text:
        mode_label = "Prepaid"
    elif bank_slug == "rwallet" and payment_mode == PaymentMode.WALLET:
        mode_label = ""
    else:
        mode_label = _MODE_LABEL_MAP.get(payment_mode, "")

    parts = [p for p in [bank_name, mode_label] if p]
    display_name = " ".join(parts)
    if last4:
        display_name = f"{display_name} ({last4})"

    match_tokens: list[str] = [bank_slug]
    if last4:
        match_tokens.append(last4)
    if "prepaid card" in lower_text:
        match_tokens.append("prepaid card")
    if "rwallet" in lower_text:
        match_tokens.append("rwallet")

    dlt_senders = [dlt_core] if len(dlt_core) >= 3 else []
    return AccountRecord(
        account_id=account_id,
        display_name=display_name,
        owner=owner,
        payment_mode=payment_mode.value,
        bank_or_issuer=bank_name,
        last4=last4,
        dlt_senders=dlt_senders,
        match_tokens=match_tokens,
        is_active=True,
        priority_rank=25,
    )


def detect_category(merchant: str, text: str, categories: list[CategoryRecord]) -> str:
    haystack = f"{merchant} {text}".lower()
    if "toll" in haystack or "fastag" in haystack or "metro" in haystack:
        return "Transport / Cab / Toll / Metro"
    for cat_name, keywords in _BUILTIN_CATEGORY_KEYWORDS:
        if any(kw in haystack for kw in keywords):
            return cat_name
    for cat in categories:
        if any(kw.lower() in haystack for kw in cat.merchant_keywords if kw):
            return cat.category_name
    return "Misc / Uncategorized"


_detect_category = detect_category


def rank_accounts(
    accounts: list[AccountRecord],
    owner: str | None = None,
    sender: str = "",
    text: str = "",
    payment_mode: PaymentMode | None = None,
) -> list[RankedAccountSuggestion]:
    """Deterministically score and rank accounts using sender, last4, mode, and O/0-normalized tokens."""
    norm_text = normalize_ocr_token(text)
    lower_text = text.lower()
    sender_core = extract_dlt_core(sender)
    last4_matches = {normalize_ocr_token(m.group(1)) for m in _LAST4_RE.finditer(text)}
    vehicle_matches = {normalize_ocr_token(m.group(1)) for m in _VEHICLE_RE.finditer(text)}

    sms_issuer = detect_bank_issuer(sender, text)
    ranked: list[RankedAccountSuggestion] = []
    for acc in accounts:
        if not acc.is_active:
            continue
        score = 0.0
        has_strong_identity_match = False

        if owner and acc.owner == owner:
            score += 15.0
        elif acc.owner == "shared":
            score += 5.0

        if payment_mode and acc.payment_mode == payment_mode.value:
            score += 25.0
        elif payment_mode == PaymentMode.NETBANKING and acc.payment_mode in {
            "UPI",
            "DEBIT_CARD",
            "NETBANKING",
        }:
            score += 10.0

        if sender_core and len(sender_core) >= 3:
            acc_cores = [extract_dlt_core(s) for s in acc.dlt_senders if s]
            if any(
                c
                and (
                    c == sender_core
                    or (len(c) >= 4 and len(sender_core) >= 4 and (c in sender_core or sender_core in c))
                )
                for c in acc_cores
            ):
                score += 30.0
                has_strong_identity_match = True

        if acc.last4:
            norm_last4 = normalize_ocr_token(acc.last4)
            if norm_last4 in last4_matches or norm_last4 in norm_text:
                score += 40.0
                has_strong_identity_match = True

        for tok in acc.match_tokens:
            clean_tok = tok.lower().strip()
            if not clean_tok:
                continue
            norm_tok = normalize_ocr_token(clean_tok)
            if norm_tok in vehicle_matches:
                score += 45.0
                has_strong_identity_match = True
            elif norm_tok and norm_tok in norm_text:
                score += 18.0
                if clean_tok not in {"upi", "credit card", "debit card", "wallet", "cash"}:
                    has_strong_identity_match = True
            elif clean_tok in lower_text:
                score += 15.0

        # Prevent cross-bank false positives (e.g. RWallet SMS matching YES BANK Wallet
        # or PNB UPI SMS matching HDFC UPI solely on owner + payment_mode).
        if sms_issuer is not None and acc.bank_or_issuer and acc.bank_or_issuer.upper() != "CASH":
            acc_issuer = detect_bank_issuer("", acc.bank_or_issuer)
            if acc_issuer is not None and acc_issuer[0] != sms_issuer[0] and not has_strong_identity_match:
                score -= 30.0

        # Priority tie-breaker (lower rank number = higher priority)
        score += max(0.0, (100 - acc.priority_rank) / 100.0)
        ranked.append(
            RankedAccountSuggestion(
                account_id=acc.account_id,
                display_name=acc.display_name,
                owner=acc.owner,
                payment_mode=acc.payment_mode,
                score=round(score, 2),
            )
        )

    ranked.sort(key=lambda r: r.score, reverse=True)
    return ranked


def bind_cash_account(payer: str | None, accounts: list[AccountRecord]) -> str | None:
    if not payer:
        return "shared_cash"
    candidate = f"{payer.lower()}_cash"
    for acc in accounts:
        if acc.account_id == candidate:
            return candidate
    return "shared_cash"


def parse_tier1_sms(
    raw_text: str,
    sender: str,
    logged_by: str,
    accounts: list[AccountRecord],
    categories: list[CategoryRecord],
    fallback_timestamp_ist: str | None = None,
) -> ExtractedExpenseItem | None:
    """Parse standard Indian bank/UPI/card/FASTag SMS deterministically.

    Returns None when the text is too ambiguous for Tier-1 and should route to Gemini Tier-2.
    """
    text = " ".join(raw_text.strip().split())
    if not text:
        return None

    if is_incoming_credit_only(text):
        return None
    if classify_non_expense_financial_sms(text) is not None:
        return None

    cleaned_for_flags = _IGNORE_IF_PAID_RE.sub("", _FUTURE_REFUND_RE.sub("", text))
    is_cc_bill = bool(_CC_BILL_PAYMENT_RE.search(cleaned_for_flags))
    is_investment = bool(_INVESTMENT_TRANSFER_RE.search(cleaned_for_flags)) and not is_cc_bill
    is_refund = bool(_REFUND_RE.search(cleaned_for_flags)) and not is_cc_bill and not is_investment
    is_debit = bool(_DEBIT_RE.search(cleaned_for_flags))

    if not (is_cc_bill or is_investment or is_refund or is_debit):
        return None

    amount = _extract_primary_amount(text)
    if amount is None or amount <= 0:
        return None

    fallback_ist = fallback_timestamp_ist or format_ist()
    tx_dt = _extract_datetime_ist(text, fallback_ist)
    payment_mode = _detect_payment_mode(text, sender)
    sanitized = _SECURITY_DISCLAIMER_RE.sub("", _IGNORE_IF_PAID_RE.sub("", text)).strip()
    lower_sanitized = sanitized.lower()
    issuer = detect_bank_issuer(sender, text)
    bank_label = issuer[1] if issuer else ""

    merchant = ""
    yesbank_match = _YESBANK_PREPAID_RE.search(sanitized)
    if yesbank_match:
        merchant = yesbank_match.group(1).strip(" .,-")
    elif "rwallet" in lower_sanitized:
        merchant = "Indian Railways RWallet"
    elif payment_mode == PaymentMode.FASTAG:
        pm = _FASTAG_PLAZA_RE.search(sanitized)
        merchant = pm.group(1).strip() if pm else "Toll Plaza"
    elif is_cc_bill:
        merchant = "SBI Card Bill Payment" if "sbi" in lower_sanitized else "Credit Card Bill Payment"
    elif is_investment:
        if "fd through" in lower_sanitized:
            entity_match = re.search(r"fd\s+through[^:]*:\s*([A-Za-z0-9 &.\-]{2,40})", sanitized, re.IGNORECASE)
            if entity_match:
                merchant = f"FD - {entity_match.group(1).strip(' .,-')}"
            else:
                merchant = "Fixed Deposit"
        elif "rbi bond" in lower_sanitized:
            merchant = "RBI Bonds"
        elif "ipo" in lower_sanitized or "allotment" in lower_sanitized:
            co_match = re.search(r"against\s+(?:the\s+)?([A-Za-z0-9 &.\-]{2,40}?)(?:\s+on\s+\d|\s+towards|\.)", sanitized, re.IGNORECASE)
            merchant = f"IPO Allotment - {co_match.group(1).strip(' .,-')}" if co_match else "IPO Allotment"
        else:
            merchant = "Investment Transfer"
    elif (bill_paid_match := _BILL_PAID_RE.search(sanitized)) is not None:
        merchant = bill_paid_match.group(1).strip(" .,-")
    elif (card_spend_match := _CARD_SPEND_AT_RE.search(sanitized)) is not None:
        merchant = card_spend_match.group(1).strip(" .,-")
    elif (hdfc_info_match := _HDFC_INFO_RE.search(sanitized)) is not None:
        info_val = hdfc_info_match.group(1).strip(" .,-")
        info_val = re.sub(r"[-:\s]*X{4,}\d+$", "", info_val).strip(" .,-")
        if "import bill" in info_val.lower():
            cleaned_imp = re.sub(r"^(?:direct|advance)\s+payment\s+of\s+import\s+bill[-\s]*", "", info_val, flags=re.IGNORECASE).strip(" .,-")
            merchant = f"Import Bill - {cleaned_imp[:40]}" if cleaned_imp else "Import Bill Payment"
        else:
            merchant = info_val[:50] if info_val else (f"{bank_label} Debit" if bank_label else "Bank Debit")
    elif (icici_info_match := _ICICI_INFO_RE.search(sanitized)) is not None:
        info_val = icici_info_match.group(1).strip(" .,-")
        merchant = f"ICICI {info_val}"[:50]
    elif (hdfc_online_match := _HDFC_ONLINE_RE.search(sanitized)) is not None:
        purpose = hdfc_online_match.group(1).strip().title()
        merchant = f"HDFC Online {purpose}"
    elif "challan payment" in lower_sanitized and "itd" in lower_sanitized:
        merchant = "Income Tax Challan (ITD)"
    elif "cpin" in lower_sanitized and "gstn" in lower_sanitized:
        merchant = "GST Payment (GSTN)"
    elif (xfer_match := _TRANSFERRED_TO_RE.search(sanitized)) is not None:
        merchant = xfer_match.group(1).strip(" .,-")
    else:
        for_match = _DATE_ON_TOKEN_RE.sub("", sanitized).strip()
        mm = _MERCHANT_AT_RE.search(for_match)
        candidate = mm.group(1).strip(" .,-") if mm else ""
        candidate = re.sub(r"\s+(?:thru|via)$", "", candidate, flags=re.IGNORECASE).strip()
        is_bad_candidate = (
            not candidate
            or not any(ch.isalpha() for ch in candidate)
            or bool(re.match(r"^(?:your\s+(?:a/c|acct?|account|sbi\s+credit\s+card|credit\s+card)|\d{1,2}[-/][A-Za-z0-9]{2,3}[-/]\d{2,4})$", candidate, re.IGNORECASE))
            or "for dispute" in candidate.lower()
            or "new bal" in candidate.lower()
        )
        if not is_bad_candidate:
            merchant = candidate
        elif bank_label:
            merchant = f"{bank_label} Account Debit"
        else:
            merchant = sender or "Unknown Merchant"

    tx_type = (
        TxType.TRANSFER_INTERNAL
        if (is_cc_bill or is_investment)
        else (TxType.REFUND if is_refund else TxType.EXPENSE)
    )
    ranked = rank_accounts(
        accounts=accounts,
        owner=logged_by,
        sender=sender,
        text=text,
        payment_mode=payment_mode,
    )
    matched_account_id: str | None = None
    if payment_mode == PaymentMode.CASH:
        matched_account_id = bind_cash_account(logged_by, accounts)
    elif ranked and ranked[0].score >= 55.0:
        matched_account_id = ranked[0].account_id

    category = (
        "Utilities & Bills"
        if is_cc_bill
        else (
            "Transport / Cab / Toll / Metro"
            if ("rwallet" in text.lower() or "best ypp" in text.lower())
            else _detect_category(merchant, text, categories)
        )
    )

    return ExtractedExpenseItem(
        tx_datetime_ist=tx_dt,
        merchant_raw=merchant,
        merchant_canonical=merchant,
        category=category,
        amount_subtotal=amount,
        tax_amount=0.0,
        optional_charge_amount=0.0,
        amount_gross=amount,
        amount_net=amount,
        payment_mode=payment_mode,
        account_id=matched_account_id,
        payer=logged_by,
        tx_type=tx_type,
        notes=f"Tier-1 SMS ({sender})" if sender else "Tier-1 SMS",
        confidence=0.95 if matched_account_id else 0.8,
    )
