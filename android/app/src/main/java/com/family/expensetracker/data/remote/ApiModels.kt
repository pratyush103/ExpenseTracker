package com.family.expensetracker.data.remote

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class AccountDto(
    @SerialName("account_id") val accountId: String,
    @SerialName("display_name") val displayName: String,
    val owner: String,
    @SerialName("payment_mode") val paymentMode: String,
    @SerialName("priority_rank") val priorityRank: Int = 100,
)

@Serializable
data class CreateAccountRequestDto(
    @SerialName("display_name") val displayName: String,
    val owner: String,
    @SerialName("payment_mode") val paymentMode: String,
    @SerialName("bank_or_issuer") val bankOrIssuer: String = "",
    val last4: String = "",
)

@Serializable
data class CategoryDto(
    @SerialName("category_id") val categoryId: String,
    @SerialName("category_name") val categoryName: String,
    @SerialName("color_key") val colorKey: String,
    @SerialName("light_hex") val lightHex: String,
    @SerialName("dark_hex") val darkHex: String,
)

@Serializable
data class IngestRequestDto(
    @SerialName("source_channel") val sourceChannel: String,
    @SerialName("raw_text") val rawText: String = "",
    @SerialName("sender_or_origin") val senderOrOrigin: String = "",
    @SerialName("timestamp_ist") val timestampIst: String? = null,
    @SerialName("account_hint") val accountHint: String? = null,
    @SerialName("payer_hint") val payerHint: String? = null,
    @SerialName("category_hint") val categoryHint: String? = null,
    @SerialName("amount_hint") val amountHint: Double? = null,
    @SerialName("note_override") val noteOverride: String? = null,
    @SerialName("file_name") val fileName: String? = null,
    @SerialName("mime_type") val mimeType: String? = null,
    @SerialName("file_base64") val fileBase64: String? = null,
    @SerialName("deduplicate_upfront") val deduplicateUpfront: Boolean = true,
)

@Serializable
data class RankedAccountDto(
    @SerialName("account_id") val accountId: String,
    @SerialName("display_name") val displayName: String,
    val owner: String,
    @SerialName("payment_mode") val paymentMode: String,
    val score: Double,
)

@Serializable
data class TxPreviewDto(
    @SerialName("tx_id") val txId: String,
    @SerialName("merchant_canonical") val merchantCanonical: String,
    @SerialName("amount_net") val amountNet: Double,
    @SerialName("tx_datetime_ist") val txDatetimeIst: String,
    val category: String = "",
    @SerialName("payment_mode") val paymentMode: String? = null,
    @SerialName("raw_text_snippet") val rawTextSnippet: String = "",
)

@Serializable
data class IngestResponseDto(
    @SerialName("raw_event_id") val rawEventId: String,
    @SerialName("tx_ids") val txIds: List<String>,
    val status: String,
    @SerialName("clarification_needed") val clarificationNeeded: Boolean,
    @SerialName("clarification_reason") val clarificationReason: String = "",
    @SerialName("ranked_accounts") val rankedAccounts: List<RankedAccountDto> = emptyList(),
    @SerialName("dedup_outcome") val dedupOutcome: String = "NONE",
    val previews: List<TxPreviewDto> = emptyList(),
)

@Serializable
data class BatchIngestRequestDto(
    val items: List<IngestRequestDto>,
)

@Serializable
data class BatchIngestResponseDto(
    val processed: Int,
    @SerialName("skipped_dups") val skippedDups: Int,
    @SerialName("skipped_credits") val skippedCredits: Int = 0,
    val failed: Int = 0,
    @SerialName("clarification_needed_count") val clarificationNeededCount: Int,
    @SerialName("tx_ids") val txIds: List<String> = emptyList(),
    val previews: List<TxPreviewDto> = emptyList(),
)

@Serializable
data class SupportingDocumentDto(
    @SerialName("raw_event_id") val rawEventId: String,
    @SerialName("file_name") val fileName: String = "",
    @SerialName("source_channel") val sourceChannel: String = "SHARE_IMAGE",
    @SerialName("received_at_ist") val receivedAtIst: String = "",
    val url: String = "",
    val note: String = "",
)

@Serializable
data class AttachDocumentRequestDto(
    @SerialName("file_name") val fileName: String,
    @SerialName("mime_type") val mimeType: String,
    @SerialName("file_base64") val fileBase64: String,
    val note: String = "",
)

@Serializable
data class StagedTransactionDto(
    @SerialName("tx_id") val txId: String,
    @SerialName("tx_datetime_ist") val txDatetimeIst: String,
    @SerialName("indian_fy") val indianFy: String = "",
    @SerialName("month_key") val monthKey: String = "",
    @SerialName("merchant_canonical") val merchantCanonical: String,
    val category: String,
    @SerialName("amount_subtotal") val amountSubtotal: Double = 0.0,
    @SerialName("tax_amount") val taxAmount: Double = 0.0,
    @SerialName("amount_gross") val amountGross: Double = 0.0,
    @SerialName("amount_net") val amountNet: Double = 0.0,
    @SerialName("tx_type") val txType: String = "EXPENSE",
    @SerialName("payment_mode") val paymentMode: String? = null,
    @SerialName("account_id") val accountId: String? = null,
    val payer: String = "shared",
    @SerialName("drive_file_url") val driveFileUrl: String = "",
    @SerialName("include_in_spend") val includeInSpend: Boolean = true,
    val status: String,
    @SerialName("clarification_reason") val clarificationReason: String = "",
    val notes: String = "",
    @SerialName("updated_at_ist") val updatedAtIst: String,
    @SerialName("supporting_documents") val supportingDocuments: List<SupportingDocumentDto> = emptyList(),
)

@Serializable
data class ExpensePatchDto(
    @SerialName("updated_at_ist") val updatedAtIst: String,
    @SerialName("account_id") val accountId: String? = null,
    @SerialName("payment_mode") val paymentMode: String? = null,
    val payer: String? = null,
    val category: String? = null,
    @SerialName("merchant_canonical") val merchantCanonical: String? = null,
    @SerialName("amount_net") val amountNet: Double? = null,
    val notes: String? = null,
    val status: String? = null,
    @SerialName("include_in_spend") val includeInSpend: Boolean? = null,
    @SerialName("keep_both") val keepBoth: Boolean = false,
    @SerialName("apply_to_merchant") val applyToMerchant: Boolean = true,
    @SerialName("apply_ignore_to_merchant") val applyIgnoreToMerchant: Boolean = false,
)

@Serializable
data class CategoryRollupDto(
    @SerialName("category_id") val categoryId: String,
    @SerialName("category_name") val categoryName: String,
    @SerialName("color_key") val colorKey: String,
    @SerialName("light_hex") val lightHex: String,
    @SerialName("dark_hex") val darkHex: String,
    @SerialName("subtotal_inr") val subtotalInr: Double,
    @SerialName("tax_inr") val taxInr: Double,
    @SerialName("net_spend_inr") val netSpendInr: Double,
    @SerialName("tx_count") val txCount: Int,
)

@Serializable
data class MemberRollupDto(
    @SerialName("member_id") val memberId: String,
    @SerialName("display_name") val displayName: String,
    @SerialName("subtotal_inr") val subtotalInr: Double,
    @SerialName("tax_inr") val taxInr: Double,
    @SerialName("net_spend_inr") val netSpendInr: Double,
    @SerialName("tx_count") val txCount: Int,
)

@Serializable
data class SummaryDto(
    val period: String,
    @SerialName("indian_fy") val indianFy: String,
    @SerialName("total_subtotal_inr") val totalSubtotalInr: Double,
    @SerialName("total_tax_inr") val totalTaxInr: Double,
    @SerialName("total_net_spend_inr") val totalNetSpendInr: Double,
    @SerialName("pending_count") val pendingCount: Int,
    @SerialName("by_category") val byCategory: List<CategoryRollupDto>,
    @SerialName("by_member") val byMember: List<MemberRollupDto>,
)

@Serializable
data class OtaVersionDto(
    @SerialName("version_code") val versionCode: Int,
    @SerialName("version_name") val versionName: String,
    @SerialName("download_url") val downloadUrl: String,
    val sha256: String,
    @SerialName("release_notes") val releaseNotes: String,
)

@Serializable
data class UploadLinkedTxDto(
    @SerialName("tx_id") val txId: String,
    @SerialName("merchant_canonical") val merchantCanonical: String,
    @SerialName("amount_net") val amountNet: Double,
    val category: String,
    val status: String,
    @SerialName("tx_datetime_ist") val txDatetimeIst: String = "",
)

@Serializable
data class UploadHistoryItemDto(
    @SerialName("raw_event_id") val rawEventId: String,
    @SerialName("received_at_ist") val receivedAtIst: String,
    @SerialName("source_channel") val sourceChannel: String,
    @SerialName("logged_by") val loggedBy: String,
    @SerialName("file_name") val fileName: String = "",
    @SerialName("raw_text") val rawText: String = "",
    @SerialName("drive_file_url") val driveFileUrl: String = "",
    @SerialName("parse_tier") val parseTier: String = "",
    val status: String,
    @SerialName("error_message") val errorMessage: String = "",
    @SerialName("tx_id") val txId: String? = null,
    @SerialName("merchant_canonical") val merchantCanonical: String? = null,
    @SerialName("amount_net") val amountNet: Double? = null,
    val category: String? = null,
    @SerialName("tx_status") val txStatus: String? = null,
    @SerialName("tx_ids") val txIds: List<String> = emptyList(),
    @SerialName("tx_count") val txCount: Int = 0,
    @SerialName("total_amount_net") val totalAmountNet: Double? = null,
    @SerialName("linked_transactions") val linkedTransactions: List<UploadLinkedTxDto> = emptyList(),
)

@Serializable
data class AppConfigDto(
    @SerialName("sheet_url") val sheetUrl: String = "",
    @SerialName("drive_folder_url") val driveFolderUrl: String = "",
)
