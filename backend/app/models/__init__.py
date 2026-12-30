"""Canonical Pydantic schemas for ingestion, extraction, reconciliation, PATCH, and summary."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class SourceChannel(StrEnum):
    SMS = "SMS"
    SHARE_IMAGE = "SHARE_IMAGE"
    SHARE_PDF = "SHARE_PDF"
    SHARE_TEXT = "SHARE_TEXT"
    QUICK_CASH = "QUICK_CASH"
    NOTIFICATION = "NOTIFICATION"
    GMAIL = "GMAIL"


class TxType(StrEnum):
    EXPENSE = "EXPENSE"
    REFUND = "REFUND"
    TRANSFER_INTERNAL = "TRANSFER_INTERNAL"
    SPLIT = "SPLIT"


class RawEventStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PARSED = "PARSED"
    SKIPPED_EXACT_DUP = "SKIPPED_EXACT_DUP"
    SKIPPED_NON_EXPENSE = "SKIPPED_NON_EXPENSE"
    FAILED = "FAILED"
    FAILED_MANUAL = "FAILED_MANUAL"


class TxStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    PENDING_CLARIFICATION = "PENDING_CLARIFICATION"
    POSSIBLE_DUP_REVIEW = "POSSIBLE_DUP_REVIEW"
    MERGED_AUTO = "MERGED_AUTO"
    FAILED_MANUAL = "FAILED_MANUAL"


class PaymentMode(StrEnum):
    UPI = "UPI"
    CREDIT_CARD = "CREDIT_CARD"
    DEBIT_CARD = "DEBIT_CARD"
    NETBANKING = "NETBANKING"
    FASTAG = "FASTAG"
    CASH = "CASH"
    WALLET = "WALLET"


class AccountRecord(BaseModel):
    account_id: str
    display_name: str
    owner: str  # "p1" | "p2" | "p3" | "shared"
    payment_mode: str
    bank_or_issuer: str = ""
    last4: str = ""
    dlt_senders: list[str] = Field(default_factory=list)
    match_tokens: list[str] = Field(default_factory=list)
    is_active: bool = True
    priority_rank: int = 100


class CategoryRecord(BaseModel):
    category_id: str
    category_name: str
    color_key: str
    light_hex: str
    dark_hex: str
    merchant_keywords: list[str] = Field(default_factory=list)
    default_gst_rate: float = 0.0


class RawEventRecord(BaseModel):
    raw_event_id: str
    received_at_ist: str
    source_channel: SourceChannel
    logged_by: str
    payload_sha256: str
    sender_or_origin: str = ""
    raw_text: str = ""
    drive_file_id: str = ""
    drive_file_url: str = ""
    parse_tier: str = ""
    status: RawEventStatus = RawEventStatus.RECEIVED
    retry_count: int = 0
    error_message: str = ""


class ExtractedExpenseItem(BaseModel):
    """Strict structured output item returned by Tier-1 parser or Gemini 3.5 Flash-Lite."""

    tx_datetime_ist: str = Field(
        description="Transaction timestamp in YYYY-MM-DD HH:MM:SS IST format."
    )
    merchant_raw: str = ""
    merchant_canonical: str = ""
    category: str = "Misc / Uncategorized"
    amount_subtotal: float = 0.0
    tax_amount: float = 0.0
    optional_charge_amount: float = 0.0
    amount_gross: float = 0.0
    amount_net: float = 0.0
    payment_mode: PaymentMode | None = None
    account_id: str | None = None
    payer: str | None = None
    order_or_bill_id: str | None = None
    ticket_or_ref_nos: str | None = None
    tx_type: TxType = TxType.EXPENSE
    is_reimbursable: bool = False
    notes: str = ""
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class GeminiExtractionResult(BaseModel):
    expenses: list[ExtractedExpenseItem] = Field(default_factory=list)


class StoredExtractedItem(ExtractedExpenseItem):
    item_id: str
    raw_event_id: str


class SupportingDocument(BaseModel):
    raw_event_id: str
    file_name: str = ""
    source_channel: SourceChannel = SourceChannel.SHARE_IMAGE
    received_at_ist: str = ""
    url: str = ""
    note: str = ""


class AttachDocumentRequest(BaseModel):
    file_name: str = Field(default="document.jpg", min_length=1, max_length=160)
    mime_type: str = Field(default="image/jpeg", min_length=1, max_length=120)
    file_base64: str = Field(min_length=1)
    note: str = ""


class StagedTransaction(BaseModel):
    tx_id: str
    tx_datetime_ist: str
    indian_fy: str
    month_key: str
    merchant_canonical: str
    category: str
    amount_subtotal: float = 0.0
    tax_amount: float = 0.0
    optional_charge_amount: float = 0.0
    amount_gross: float = 0.0
    amount_net: float = 0.0
    tx_type: TxType = TxType.EXPENSE
    payment_mode: PaymentMode | None = None
    account_id: str | None = None
    payer: str = "shared"
    logged_by: str = "p1"
    order_or_bill_id: str | None = None
    ticket_or_ref_nos: str | None = None
    drive_file_url: str = ""
    is_reimbursable: bool = False
    include_in_spend: bool = True
    split_group_id: str | None = None
    status: TxStatus = TxStatus.PENDING_CLARIFICATION
    clarification_reason: str = ""
    is_locked_by_user: bool = False
    merged_raw_event_ids: list[str] = Field(default_factory=list)
    notes: str = ""
    updated_at_ist: str
    supporting_documents: list[SupportingDocument] = Field(default_factory=list)


class AuditLogEntry(BaseModel):
    log_id: str
    timestamp_ist: str
    component: str
    action: str
    raw_event_id: str = ""
    tx_id: str = ""
    gemini_tokens_in: int = 0
    gemini_tokens_out: int = 0
    est_cost_usd: float = 0.0
    dedup_outcome: str = ""
    status: str = "OK"
    details: str = ""


class IngestRequest(BaseModel):
    source_channel: SourceChannel
    raw_text: str = ""
    sender_or_origin: str = ""
    timestamp_ist: str | None = None
    account_hint: str | None = None
    payer_hint: str | None = None
    category_hint: str | None = None
    amount_hint: float | None = None
    note_override: str | None = None
    message_id: str | None = None
    file_name: str | None = None
    mime_type: str | None = None
    file_base64: str | None = None
    deduplicate_upfront: bool = True


class RankedAccountSuggestion(BaseModel):
    account_id: str
    display_name: str
    owner: str
    payment_mode: str
    score: float


class TxPreview(BaseModel):
    tx_id: str
    merchant_canonical: str
    amount_net: float
    tx_datetime_ist: str
    category: str = ""
    payment_mode: str | None = None
    raw_text_snippet: str = ""


class IngestResponse(BaseModel):
    raw_event_id: str
    tx_ids: list[str]
    status: str
    clarification_needed: bool
    clarification_reason: str = ""
    ranked_accounts: list[RankedAccountSuggestion] = Field(default_factory=list)
    dedup_outcome: str = "NONE"
    previews: list[TxPreview] = Field(default_factory=list)


class BatchIngestRequest(BaseModel):
    items: list[IngestRequest] = Field(min_length=1, max_length=50)


class BatchIngestResponse(BaseModel):
    processed: int
    skipped_dups: int
    skipped_credits: int = 0
    skipped_non_expense: int = 0
    failed: int = 0
    clarification_needed_count: int
    tx_ids: list[str] = Field(default_factory=list)
    previews: list[TxPreview] = Field(default_factory=list)


class SplitLeg(BaseModel):
    account_id: str
    payment_mode: PaymentMode
    amount_net: float = Field(gt=0)
    payer: str | None = None
    notes: str = ""


class ExpensePatchRequest(BaseModel):
    updated_at_ist: str
    account_id: str | None = None
    payment_mode: PaymentMode | None = None
    payer: str | None = None
    category: str | None = None
    merchant_canonical: str | None = None
    tx_datetime_ist: str | None = None
    amount_net: float | None = None
    amount_subtotal: float | None = None
    tax_amount: float | None = None
    notes: str | None = None
    status: TxStatus | None = None
    include_in_spend: bool | None = None
    keep_both: bool = False
    apply_to_merchant: bool = True
    apply_ignore_to_merchant: bool = False
    split_legs: list[SplitLeg] | None = None


class CategoryRollup(BaseModel):
    category_id: str
    category_name: str
    color_key: str
    light_hex: str
    dark_hex: str
    subtotal_inr: float
    tax_inr: float
    net_spend_inr: float
    tx_count: int


class MemberRollup(BaseModel):
    member_id: str
    display_name: str
    subtotal_inr: float
    tax_inr: float
    net_spend_inr: float
    tx_count: int


class SummaryResponse(BaseModel):
    period: str
    indian_fy: str
    total_subtotal_inr: float
    total_tax_inr: float
    total_net_spend_inr: float
    pending_count: int
    by_category: list[CategoryRollup]
    by_member: list[MemberRollup]


class OtaVersionResponse(BaseModel):
    version_code: int
    version_name: str
    download_url: str
    sha256: str
    release_notes: str


class CreateAccountRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    owner: str = "p1"  # "p1" | "p2" | "p3" | "shared"
    payment_mode: PaymentMode
    bank_or_issuer: str = ""
    last4: str = ""
    dlt_senders: list[str] = Field(default_factory=list)
    match_tokens: list[str] = Field(default_factory=list)


class ReparsePendingResponse(BaseModel):
    scanned: int
    confirmed: int
    updated_still_pending: int
    dismissed_credits: int
    dismissed_non_expense: int = 0
    accounts_created: list[str] = Field(default_factory=list)


class RecategorizeResponse(BaseModel):
    scanned: int
    updated: int
    by_category: dict[str, int] = Field(default_factory=dict)
    engine: str = "fallback"
    unique_merchants: int = 0
    tokens_in: int = 0
    est_cost_usd: float = 0.0


class UploadLinkedTransaction(BaseModel):
    tx_id: str
    merchant_canonical: str
    amount_net: float
    category: str
    status: TxStatus
    tx_datetime_ist: str = ""


class UploadHistoryItem(BaseModel):
    raw_event_id: str
    received_at_ist: str
    source_channel: SourceChannel
    logged_by: str
    file_name: str = ""
    raw_text: str = ""
    drive_file_url: str = ""
    parse_tier: str = ""
    status: RawEventStatus
    error_message: str = ""
    tx_id: str | None = None
    merchant_canonical: str | None = None
    amount_net: float | None = None
    category: str | None = None
    tx_status: TxStatus | None = None
    tx_ids: list[str] = Field(default_factory=list)
    tx_count: int = 0
    total_amount_net: float | None = None
    linked_transactions: list[UploadLinkedTransaction] = Field(default_factory=list)


class AppConfigResponse(BaseModel):
    sheet_url: str = ""
    drive_folder_url: str = ""
