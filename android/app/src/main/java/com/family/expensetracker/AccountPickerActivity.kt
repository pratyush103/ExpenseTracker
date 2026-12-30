package com.family.expensetracker

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AttachFile
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.PictureAsPdf
import androidx.compose.material.icons.outlined.ReceiptLong
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.FileProvider
import com.family.expensetracker.capture.ImageDownscaler
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.CachedAccountEntity
import com.family.expensetracker.data.local.CachedCategoryEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.AttachDocumentRequestDto
import com.family.expensetracker.data.remote.CreateAccountRequestDto
import com.family.expensetracker.data.remote.ExpensePatchDto
import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.data.remote.SupportingDocumentDto
import com.family.expensetracker.notification.ClarificationNotifier
import com.family.expensetracker.ui.components.openPersistedDocument
import com.family.expensetracker.ui.theme.ExpenseTrackerTheme
import com.family.expensetracker.ui.theme.LocalChartPalette
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Strips trailing ":ss" from IST timestamps without slicing single-digit hours
 * (e.g. "2026-06-25 8:33:04" -> "2026-06-25 8:33").
 */
fun formatDisplayDateTime(ts: String): String {
    val clean = ts.trim()
    return if (clean.count { it == ':' } >= 2) clean.substringBeforeLast(':') else clean
}

private val MEMBER_PREFIX_RE = Regex("^(?:pratyush|utkarsh|dipashri)\\s+", RegexOption.IGNORE_CASE)
private val REF_HEADER_RE = Regex(
    "^(?:tier-?\\d+\\s+)?(sms|email|gmail|pdf|receipt|image|notification|quick\\s*cash|note|gemini)(?:\\s*\\(([^)]+)\\))?$",
    RegexOption.IGNORE_CASE,
)
private val FRAUD_DISCLAIMER_RE = Regex(
    "\\s*(?:not\\s+u\\?\\s*fwd\\b|if\\s+not\\s+done\\s+by\\s+you\\b|to\\s+block\\s+(?:upi|card)\\b|call\\s+\\d{4,}\\s+if\\s+not\\b).*$",
    setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL),
)

data class ReferenceEntry(
    val sourceLabel: String,
    val sender: String,
    val body: String,
)

private fun normalizeSourceLabel(raw: String): String = when (raw.trim().lowercase()) {
    "sms" -> "SMS"
    "email", "gmail" -> "Email"
    "pdf" -> "PDF"
    "image" -> "Image"
    "receipt" -> "Receipt"
    "notification" -> "Alert"
    "quick cash" -> "Quick Cash"
    "note" -> "Note"
    "gemini" -> "Parsed"
    else -> raw.trim().ifBlank { "Reference" }
}

private fun stripBoilerplate(body: String): String {
    val clean = body.trim().replace(Regex("\\s+"), " ")
    val stripped = FRAUD_DISCLAIMER_RE.replace(clean, "").trim().trimEnd('.', '-', ' ')
    return stripped.ifBlank { clean }
}

/**
 * Parses pipe-separated backend notes (including merged multi-SMS records) into
 * structured reference entries with normalized source badges, sender IDs, and
 * boilerplate fraud disclaimers stripped for readability.
 */
fun parseReferenceEntries(rawContext: String): List<ReferenceEntry> {
    val parts = rawContext.split(" | ").map { it.trim() }.filter { it.isNotBlank() }
    if (parts.isEmpty()) return emptyList()

    val entries = mutableListOf<ReferenceEntry>()
    var i = 0
    while (i < parts.size) {
        val current = parts[i]
        val match = REF_HEADER_RE.matchEntire(current)
        if (match != null) {
            val sourceLabel = normalizeSourceLabel(match.groupValues[1])
            val sender = match.groupValues[2].trim()
            val nextBody = if (i + 1 < parts.size && REF_HEADER_RE.matchEntire(parts[i + 1]) == null) {
                i += 1
                stripBoilerplate(parts[i])
            } else {
                ""
            }
            entries.add(ReferenceEntry(sourceLabel = sourceLabel, sender = sender, body = nextBody))
        } else {
            entries.add(
                ReferenceEntry(
                    sourceLabel = "Reference",
                    sender = "",
                    body = stripBoilerplate(current),
                )
            )
        }
        i += 1
    }
    return entries.filter { it.body.isNotBlank() || it.sender.isNotBlank() }
}

/**
 * Removes redundant member-name prefixes ("Pratyush ", "Utkarsh ", "Dipashri ")
 * and normalizes cash labels ("Pratyush Cash", "Business Petty Cash") to "Cash".
 */
fun cleanAccountDisplayName(displayName: String, paymentMode: String): String {
    val stripped = displayName.trim().replace(MEMBER_PREFIX_RE, "").trim()
    if (paymentMode.equals("CASH", ignoreCase = true)) {
        val lower = stripped.lowercase()
        if (lower == "cash" || lower == "business petty cash" || lower == "petty cash") {
            return "Cash"
        }
    }
    return stripped.ifBlank { displayName.trim() }
}

/**
 * Filters accounts for the currently selected payer so only that payer's accounts
 * (plus shared non-cash accounts like the business FASTag) are shown.
 * When payer == "shared", shows shared accounts (including shared Cash).
 */
fun accountsForPayer(
    accounts: List<CachedAccountEntity>,
    payer: String,
    selectedAccountId: String = "",
): List<CachedAccountEntity> {
    val p = payer.lowercase().trim()
    return accounts
        .filter { acc ->
            val owner = acc.owner.lowercase().trim()
            val isSelected = selectedAccountId.isNotBlank() && acc.accountId == selectedAccountId
            if (p == "shared") {
                owner == "shared" || isSelected
            } else {
                owner == p ||
                    (owner == "shared" && !acc.paymentMode.equals("CASH", ignoreCase = true)) ||
                    isSelected
            }
        }
        .sortedWith(
            compareBy<CachedAccountEntity> { if (it.paymentMode.equals("CASH", ignoreCase = true)) 0 else 1 }
                .thenBy { it.priorityRank }
        )
}

/**
 * Translucent clarification modal showing full transaction context (merchant, date/time, original SMS)
 * immediately from Intent extras while refreshing live transaction & account lists from the API.
 */
class AccountPickerActivity : ComponentActivity() {

    companion object {
        const val RESULT_ACTION = "result_action"
        const val RESULT_TX_ID = "result_tx_id"
        const val RESULT_INCLUDE_IN_SPEND = "result_include_in_spend"
        const val RESULT_APPLY_ALL = "result_apply_all"
        const val RESULT_MERCHANT = "result_merchant"
    }

    @OptIn(ExperimentalLayoutApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val txId = intent.getStringExtra(ClarificationNotifier.EXTRA_TX_ID).orEmpty()
        val notifId = intent.getIntExtra(ClarificationNotifier.EXTRA_NOTIFICATION_ID, 0)
        val extraMerchant = intent.getStringExtra(ClarificationNotifier.EXTRA_MERCHANT).orEmpty()
        val extraAmount = if (intent.hasExtra(ClarificationNotifier.EXTRA_AMOUNT)) {
            intent.getDoubleExtra(ClarificationNotifier.EXTRA_AMOUNT, 0.0)
        } else null
        val extraDateTime = intent.getStringExtra(ClarificationNotifier.EXTRA_DATETIME).orEmpty()
        val extraRawText = intent.getStringExtra(ClarificationNotifier.EXTRA_RAW_TEXT).orEmpty()
        val extraCategory = intent.getStringExtra(ClarificationNotifier.EXTRA_CATEGORY).orEmpty()
        val extraPaymentMode = intent.getStringExtra(ClarificationNotifier.EXTRA_PAYMENT_MODE).orEmpty()
        val extraDriveUrl = intent.getStringExtra(ClarificationNotifier.EXTRA_DRIVE_URL).orEmpty()

        val prefs = SecurePrefs(applicationContext)

        setContent {
            ExpenseTrackerTheme(dynamicColor = prefs.dynamicColorEnabled) {
                val scope = rememberCoroutineScope()
                val palette = LocalChartPalette.current
                var tx by remember { mutableStateOf<StagedTransactionDto?>(null) }
                var accounts by remember { mutableStateOf<List<CachedAccountEntity>>(emptyList()) }
                var categories by remember { mutableStateOf<List<CachedCategoryEntity>>(emptyList()) }
                var selectedAccountId by remember { mutableStateOf("") }
                var selectedMode by remember { mutableStateOf(extraPaymentMode.ifBlank { "UPI" }) }
                var payer by remember { mutableStateOf(prefs.activeMemberId) }
                var merchantDisplay by remember { mutableStateOf(extraMerchant.ifBlank { "Assign Payment Account" }) }
                var dateTimeDisplay by remember { mutableStateOf(extraDateTime) }
                var rawContextDisplay by remember { mutableStateOf(extraRawText) }
                var driveFileUrl by remember { mutableStateOf(extraDriveUrl) }
                var supportingDocs by remember { mutableStateOf<List<SupportingDocumentDto>>(emptyList()) }
                var isUploadingDoc by remember { mutableStateOf(false) }
                var showAttachDialog by remember { mutableStateOf(false) }
                var cameraDocUri by remember { mutableStateOf<Uri?>(null) }
                var cameraDocName by remember { mutableStateOf("") }
                var hasAttachedDoc by remember { mutableStateOf(false) }
                var amountText by remember { mutableStateOf(extraAmount?.let { "%.2f".format(it) }.orEmpty()) }
                var category by remember { mutableStateOf(extraCategory.ifBlank { "Misc / Uncategorized" }) }
                var applyToMerchant by remember { mutableStateOf(true) }
                var isLoading by remember { mutableStateOf(true) }
                var isSaving by remember { mutableStateOf(false) }
                var savingLabel by remember { mutableStateOf("Saving…") }
                var showIgnoreDialog by remember { mutableStateOf(false) }
                var errorText by remember { mutableStateOf("") }

                // Inline "+ Add Bank / Card Account" form state
                var showAddAccount by remember { mutableStateOf(false) }
                var newAccName by remember { mutableStateOf("") }
                var newAccMode by remember { mutableStateOf(extraPaymentMode.ifBlank { "UPI" }) }
                var newAccLast4 by remember { mutableStateOf("") }
                var isSavingAccount by remember { mutableStateOf(false) }

                suspend fun loadTx() {
                    isLoading = true
                    errorText = ""
                    withContext(Dispatchers.IO) {
                        val db = AppDatabase.get(applicationContext)
                        accounts = db.metadataDao().getAccounts()
                        categories = db.metadataDao().getCategories()
                        val api = ApiClientFactory.create(applicationContext)
                        if (api == null) {
                            errorText = "API URL or token not configured in Settings."
                            return@withContext
                        }
                        // Always refresh live accounts & categories so Room upgrades / stale ETags never leave only Cash.
                        runCatching {
                            val accResp = api.getAccounts(null)
                            if (accResp.isSuccessful) {
                                accResp.headers()["ETag"]?.let { prefs.accountsEtag = it }
                                accResp.body()?.let { list ->
                                    if (list.isNotEmpty()) {
                                        val mapped = list.map {
                                            CachedAccountEntity(
                                                accountId = it.accountId,
                                                displayName = it.displayName,
                                                owner = it.owner,
                                                paymentMode = it.paymentMode,
                                                priorityRank = it.priorityRank,
                                            )
                                        }
                                        db.metadataDao().replaceAccounts(mapped)
                                        accounts = mapped.sortedBy { it.priorityRank }
                                    }
                                }
                            }
                        }
                        runCatching {
                            val catResp = api.getCategories(null)
                            if (catResp.isSuccessful) {
                                catResp.headers()["ETag"]?.let { prefs.categoriesEtag = it }
                                catResp.body()?.let { list ->
                                    if (list.isNotEmpty()) {
                                        val mapped = list.map {
                                            CachedCategoryEntity(
                                                categoryId = it.categoryId,
                                                categoryName = it.categoryName,
                                                colorKey = it.colorKey,
                                                lightHex = it.lightHex,
                                                darkHex = it.darkHex,
                                            )
                                        }
                                        db.metadataDao().replaceCategories(mapped)
                                        categories = mapped
                                    }
                                }
                            }
                        }
                        if (txId.isBlank()) {
                            return@withContext
                        }
                        runCatching {
                            val match = runCatching { api.getExpense(txId) }.getOrNull()
                                ?: api.getPending().firstOrNull { it.txId == txId }
                            if (match != null) {
                                tx = match
                                merchantDisplay = match.merchantCanonical
                                dateTimeDisplay = match.txDatetimeIst
                                if (match.notes.isNotBlank()) rawContextDisplay = match.notes
                                if (match.driveFileUrl.isNotBlank()) driveFileUrl = match.driveFileUrl
                                supportingDocs = match.supportingDocuments
                                amountText = "%.2f".format(match.amountNet)
                                payer = match.payer
                                category = match.category
                                selectedAccountId = match.accountId.orEmpty()
                                selectedMode = match.paymentMode ?: selectedMode
                            } else {
                                errorText = "Transaction not found (may have been removed or synced)."
                            }
                        }.onFailure { err ->
                            errorText = "Could not load transaction: ${err.message ?: "Network / rate limit"}"
                        }
                    }
                    isLoading = false
                }

                LaunchedEffect(txId) { loadTx() }

                fun uploadSupportingUri(uri: Uri, fallbackName: String) {
                    val currentTx = tx ?: run {
                        errorText = "Transaction is still loading — try again in a moment."
                        return
                    }
                    isUploadingDoc = true
                    errorText = ""
                    scope.launch {
                        val res = runCatching {
                            withContext(Dispatchers.IO) {
                                val api = ApiClientFactory.create(applicationContext)
                                    ?: error("API not configured")
                                val displayName = runCatching {
                                    contentResolver.query(
                                        uri,
                                        arrayOf(OpenableColumns.DISPLAY_NAME),
                                        null,
                                        null,
                                        null,
                                    )?.use { cursor ->
                                        if (cursor.moveToFirst()) {
                                            val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                                            if (idx >= 0) cursor.getString(idx)?.takeIf { it.isNotBlank() } else null
                                        } else null
                                    }
                                }.getOrNull() ?: fallbackName
                                val resolvedMime = contentResolver.getType(uri).orEmpty()
                                val isPdf = resolvedMime.contains("pdf", ignoreCase = true) ||
                                    displayName.endsWith(".pdf", ignoreCase = true)
                                val bytes = if (isPdf) {
                                    contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                        ?: error("Could not read PDF file")
                                } else {
                                    ImageDownscaler.downscaleToJpegBytes(applicationContext, uri)
                                }
                                val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
                                api.attachDocument(
                                    txId = currentTx.txId,
                                    request = AttachDocumentRequestDto(
                                        fileName = displayName,
                                        mimeType = if (isPdf) "application/pdf" else "image/jpeg",
                                        fileBase64 = b64,
                                    ),
                                )
                            }
                        }
                        res.onSuccess { updatedTx ->
                            tx = updatedTx
                            if (updatedTx.driveFileUrl.isNotBlank()) driveFileUrl = updatedTx.driveFileUrl
                            supportingDocs = updatedTx.supportingDocuments
                            hasAttachedDoc = true
                        }.onFailure { err ->
                            errorText = "Attach failed: ${err.message ?: "Network error"}"
                        }
                        isUploadingDoc = false
                    }
                }

                val attachFileLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.OpenDocument()
                ) { uri ->
                    if (uri != null) {
                        uploadSupportingUri(uri, "supporting_doc")
                    }
                }

                val attachCameraLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.TakePicture()
                ) { success ->
                    val uri = cameraDocUri
                    if (success && uri != null) {
                        uploadSupportingUri(uri, cameraDocName.ifBlank { "supporting_photo.jpg" })
                    }
                }

                Box(
                    modifier = Modifier.fillMaxSize().padding(20.dp).imePadding(),
                    contentAlignment = Alignment.BottomCenter,
                ) {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier
                                .verticalScroll(rememberScrollState())
                                .padding(20.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            if (isSaving) {
                                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                            }

                            Text(
                                text = merchantDisplay,
                                style = MaterialTheme.typography.headlineSmall,
                            )

                            // Styled transaction context & original SMS / receipt reference card
                            if (dateTimeDisplay.isNotBlank() || rawContextDisplay.isNotBlank()) {
                                val refEntries = remember(rawContextDisplay) {
                                    parseReferenceEntries(rawContextDisplay)
                                }
                                val isSmsRef = refEntries.any {
                                    it.sourceLabel.equals("SMS", ignoreCase = true) ||
                                        it.sourceLabel.equals("Alert", ignoreCase = true)
                                }
                                Surface(
                                    shape = RoundedCornerShape(12.dp),
                                    color = MaterialTheme.colorScheme.surfaceContainerHighest,
                                    border = BorderStroke(
                                        1.dp,
                                        MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
                                    ),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Column(
                                        modifier = Modifier.padding(12.dp),
                                        verticalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        val firstEntry = refEntries.firstOrNull()
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                        ) {
                                            Row(
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                modifier = Modifier.weight(1f).padding(end = 8.dp),
                                            ) {
                                                Icon(
                                                    imageVector = if (isSmsRef) Icons.Outlined.Sms else Icons.Outlined.ReceiptLong,
                                                    contentDescription = null,
                                                    tint = MaterialTheme.colorScheme.primary,
                                                    modifier = Modifier.size(16.dp),
                                                )
                                                Text(
                                                    text = buildString {
                                                        if (dateTimeDisplay.isNotBlank()) {
                                                            append(formatDisplayDateTime(dateTimeDisplay))
                                                        } else {
                                                            append(firstEntry?.sourceLabel ?: "Reference")
                                                        }
                                                    },
                                                    style = MaterialTheme.typography.labelMedium,
                                                    fontWeight = FontWeight.Medium,
                                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                    maxLines = 1,
                                                    overflow = TextOverflow.Ellipsis,
                                                )
                                            }
                                            if (firstEntry != null && (firstEntry.sender.isNotBlank() || firstEntry.sourceLabel.isNotBlank())) {
                                                Surface(
                                                    shape = RoundedCornerShape(50),
                                                    color = MaterialTheme.colorScheme.primaryContainer,
                                                ) {
                                                    Text(
                                                        text = firstEntry.sender.ifBlank { firstEntry.sourceLabel },
                                                        style = MaterialTheme.typography.labelSmall,
                                                        fontWeight = FontWeight.SemiBold,
                                                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                                                        maxLines = 1,
                                                        overflow = TextOverflow.Ellipsis,
                                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                                    )
                                                }
                                            }
                                        }

                                        refEntries.forEachIndexed { idx, entry ->
                                            if (idx > 0) {
                                                HorizontalDivider(
                                                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
                                                )
                                                if (entry.sender.isNotBlank() || entry.sourceLabel != firstEntry?.sourceLabel) {
                                                    Row(
                                                        modifier = Modifier.fillMaxWidth(),
                                                        horizontalArrangement = Arrangement.End,
                                                    ) {
                                                        Surface(
                                                            shape = RoundedCornerShape(50),
                                                            color = MaterialTheme.colorScheme.secondaryContainer,
                                                        ) {
                                                            Text(
                                                                text = entry.sender.ifBlank { entry.sourceLabel },
                                                                style = MaterialTheme.typography.labelSmall,
                                                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                                                maxLines = 1,
                                                                overflow = TextOverflow.Ellipsis,
                                                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                                                            )
                                                        }
                                                    }
                                                }
                                            }
                                            if (entry.body.isNotBlank()) {
                                                Text(
                                                    text = entry.body,
                                                    style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                                                    color = MaterialTheme.colorScheme.onSurface,
                                                )
                                            }
                                        }
                                    }
                                }
                            }

                            val docsToShow = if (supportingDocs.isNotEmpty()) {
                                supportingDocs
                            } else if (driveFileUrl.isNotBlank()) {
                                listOf(
                                    SupportingDocumentDto(
                                        rawEventId = txId,
                                        fileName = "Uploaded Document",
                                        sourceChannel = "SHARE_IMAGE",
                                        url = driveFileUrl,
                                    )
                                )
                            } else {
                                emptyList()
                            }

                            if (docsToShow.isNotEmpty()) {
                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Text(
                                        text = "Supporting Documents (${docsToShow.size})",
                                        style = MaterialTheme.typography.labelMedium,
                                    )
                                    docsToShow.forEach { doc ->
                                        Surface(
                                            shape = RoundedCornerShape(10.dp),
                                            color = MaterialTheme.colorScheme.surfaceContainerLow,
                                            modifier = Modifier.fillMaxWidth(),
                                        ) {
                                            Row(
                                                modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                            ) {
                                                Icon(
                                                    imageVector = if (doc.sourceChannel.contains("PDF", ignoreCase = true)) {
                                                        Icons.Default.PictureAsPdf
                                                    } else {
                                                        Icons.Default.Description
                                                    },
                                                    contentDescription = null,
                                                    tint = MaterialTheme.colorScheme.primary,
                                                    modifier = Modifier.size(18.dp),
                                                )
                                                Text(
                                                    text = doc.fileName.ifBlank { "Uploaded Document" },
                                                    style = MaterialTheme.typography.bodySmall,
                                                    maxLines = 1,
                                                    overflow = TextOverflow.Ellipsis,
                                                    modifier = Modifier.weight(1f),
                                                )
                                                TextButton(
                                                    onClick = {
                                                        scope.launch {
                                                            openPersistedDocument(
                                                                applicationContext,
                                                                doc.url,
                                                                doc.fileName.ifBlank { merchantDisplay.ifBlank { "receipt" } },
                                                            ).onFailure { err ->
                                                                errorText = "Could not open document: ${err.message}"
                                                            }
                                                        }
                                                    },
                                                ) { Text("View") }
                                            }
                                        }
                                    }
                                }
                            }

                            if (tx != null) {
                                OutlinedButton(
                                    onClick = { showAttachDialog = true },
                                    enabled = !isUploadingDoc && !isSaving,
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    if (isUploadingDoc) {
                                        CircularProgressIndicator(
                                            modifier = Modifier.size(16.dp),
                                            strokeWidth = 2.dp,
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text("Uploading Document…")
                                    } else {
                                        Icon(
                                            imageVector = Icons.Default.AttachFile,
                                            contentDescription = null,
                                            modifier = Modifier.size(18.dp),
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text("Attach Supporting Document")
                                    }
                                }
                            }

                            OutlinedTextField(
                                value = merchantDisplay,
                                onValueChange = { merchantDisplay = it },
                                label = { Text("Merchant") },
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )

                            OutlinedTextField(
                                value = amountText,
                                onValueChange = { amountText = it },
                                label = { Text("Amount (₹) — edit only if wrong") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )

                            Text("Category", style = MaterialTheme.typography.labelMedium)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                val catOptions = if (categories.isEmpty()) {
                                    listOf(
                                        CachedCategoryEntity("transport", "Transport / Cab / Toll / Metro", "cat_blue", "#1E6091", "#64B5F6"),
                                        CachedCategoryEntity("dining", "Dining & Food", "cat_coral", "#C85A32", "#FF8A65"),
                                        CachedCategoryEntity("groceries", "Groceries & Essentials", "cat_emerald", "#2D7D5F", "#66BB9A"),
                                        CachedCategoryEntity("utilities", "Utilities & Bills", "cat_indigo", "#4C56A8", "#9FA8DA"),
                                        CachedCategoryEntity("shopping", "Shopping & Lifestyle", "cat_plum", "#8E4585", "#CE93D8"),
                                        CachedCategoryEntity("health", "Health & Pharmacy", "cat_teal", "#00796B", "#4DB6AC"),
                                        CachedCategoryEntity("lodging", "Lodging", "cat_ochre", "#B27A00", "#FFD54F"),
                                        CachedCategoryEntity("misc", "Misc / Uncategorized", "cat_slate", "#5C6B73", "#B0BEC5"),
                                    )
                                } else categories
                                catOptions.forEach { cat ->
                                    FilterChip(
                                        selected = category.equals(cat.categoryName, ignoreCase = true),
                                        onClick = { category = cat.categoryName },
                                        leadingIcon = {
                                            Box(
                                                modifier = Modifier
                                                    .size(8.dp)
                                                    .clip(CircleShape)
                                                    .background(palette.colorForKey(cat.colorKey)),
                                            )
                                        },
                                        label = { Text(cat.categoryName.substringBefore(" /")) },
                                    )
                                }
                            }

                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                                    Text(
                                        text = "Apply to all past & future",
                                        style = MaterialTheme.typography.bodyMedium,
                                    )
                                    Text(
                                        text = if (applyToMerchant) {
                                            "Updates past transactions for this merchant & saves rule"
                                        } else {
                                            "Only updates this transaction"
                                        },
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                                Switch(
                                    checked = applyToMerchant,
                                    onCheckedChange = { applyToMerchant = it },
                                )
                            }

                            Text("Who Paid?", style = MaterialTheme.typography.labelMedium)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf(
                                    "p1" to "Pratyush",
                                    "p2" to "Utkarsh",
                                    "p3" to "Dipashri",
                                    "shared" to "Shared",
                                ).forEach { (id, label) ->
                                    FilterChip(
                                        selected = payer == id,
                                        onClick = {
                                            payer = id
                                            if (selectedAccountId.endsWith("_cash", ignoreCase = true)) {
                                                selectedAccountId = "${id}_cash"
                                                selectedMode = "CASH"
                                            } else if (selectedAccountId.isNotBlank()) {
                                                val currentAcc = accounts.firstOrNull { it.accountId == selectedAccountId }
                                                if (currentAcc != null) {
                                                    val accOwner = currentAcc.owner.lowercase().trim()
                                                    if (accOwner != id && accOwner != "shared") {
                                                        selectedAccountId = ""
                                                    }
                                                }
                                            }
                                        },
                                        label = { Text(label) },
                                    )
                                }
                            }

                            Text("Which Account?", style = MaterialTheme.typography.labelMedium)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                val fallback = if (accounts.isEmpty()) {
                                    listOf(
                                        CachedAccountEntity("p1_cash", "Cash", "p1", "CASH", 10),
                                        CachedAccountEntity("p2_cash", "Cash", "p2", "CASH", 11),
                                        CachedAccountEntity("p3_cash", "Cash", "p3", "CASH", 12),
                                        CachedAccountEntity("shared_cash", "Cash", "shared", "CASH", 13),
                                    )
                                } else accounts
                                val visibleAccounts = accountsForPayer(fallback, payer, selectedAccountId)
                                visibleAccounts.forEach { acc ->
                                    FilterChip(
                                        selected = selectedAccountId == acc.accountId,
                                        onClick = {
                                            selectedAccountId = acc.accountId
                                            selectedMode = acc.paymentMode
                                        },
                                        label = { Text(cleanAccountDisplayName(acc.displayName, acc.paymentMode)) },
                                    )
                                }
                            }

                            TextButton(
                                onClick = { showAddAccount = !showAddAccount },
                                modifier = Modifier.align(Alignment.Start),
                            ) {
                                Text(
                                    if (showAddAccount) "Hide Add Account Form" else "+ Add Bank / Card Account"
                                )
                            }

                            if (showAddAccount) {
                                Card(
                                    colors = CardDefaults.cardColors(
                                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                                    ),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Column(
                                        modifier = Modifier.padding(12.dp),
                                        verticalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        OutlinedTextField(
                                            value = newAccName,
                                            onValueChange = { newAccName = it },
                                            label = { Text("Account Name (e.g. YES BANK Prepaid)") },
                                            singleLine = true,
                                            modifier = Modifier.fillMaxWidth(),
                                        )
                                        Text("Payment Mode", style = MaterialTheme.typography.labelMedium)
                                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                            listOf(
                                                "UPI" to "UPI",
                                                "CREDIT_CARD" to "Credit Card",
                                                "DEBIT_CARD" to "Debit Card",
                                                "WALLET" to "Wallet",
                                                "NETBANKING" to "Bank",
                                                "FASTAG" to "FASTag",
                                                "CASH" to "Cash",
                                            ).forEach { (mode, label) ->
                                                FilterChip(
                                                    selected = newAccMode == mode,
                                                    onClick = { newAccMode = mode },
                                                    label = { Text(label) },
                                                )
                                            }
                                        }
                                        OutlinedTextField(
                                            value = newAccLast4,
                                            onValueChange = { input ->
                                                newAccLast4 = input.filter { it.isLetterOrDigit() }.take(4)
                                            },
                                            label = { Text("Last 4 digits (optional)") },
                                            singleLine = true,
                                            modifier = Modifier.fillMaxWidth(),
                                        )
                                        Button(
                                            enabled = !isSavingAccount && newAccName.isNotBlank(),
                                            onClick = {
                                                scope.launch {
                                                    isSavingAccount = true
                                                    errorText = ""
                                                    val res = runCatching {
                                                        withContext(Dispatchers.IO) {
                                                            val api = ApiClientFactory.create(applicationContext)
                                                                ?: error("API not configured")
                                                            val created = api.createAccount(
                                                                CreateAccountRequestDto(
                                                                    displayName = newAccName.trim(),
                                                                    owner = payer,
                                                                    paymentMode = newAccMode,
                                                                    bankOrIssuer = newAccName.trim().substringBefore(" "),
                                                                    last4 = newAccLast4.trim(),
                                                                )
                                                            )
                                                            val entity = CachedAccountEntity(
                                                                accountId = created.accountId,
                                                                displayName = created.displayName,
                                                                owner = created.owner,
                                                                paymentMode = created.paymentMode,
                                                                priorityRank = created.priorityRank,
                                                            )
                                                            val db = AppDatabase.get(applicationContext)
                                                            db.metadataDao().upsertAccounts(listOf(entity))
                                                            entity to db.metadataDao().getAccounts()
                                                        }
                                                    }
                                                    res.onSuccess { (entity, allAccounts) ->
                                                        accounts = allAccounts
                                                        selectedAccountId = entity.accountId
                                                        selectedMode = entity.paymentMode
                                                        newAccName = ""
                                                        newAccLast4 = ""
                                                        showAddAccount = false
                                                    }.onFailure { err ->
                                                        errorText = "Could not create account: ${err.message}"
                                                    }
                                                    isSavingAccount = false
                                                }
                                            },
                                            modifier = Modifier.fillMaxWidth(),
                                        ) {
                                            Text(if (isSavingAccount) "Saving…" else "Save Account")
                                        }
                                    }
                                }
                            }

                            if (isLoading) {
                                Text(
                                    text = "Loading live transaction & accounts…",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }

                            if (errorText.isNotBlank()) {
                                Text(errorText, color = MaterialTheme.colorScheme.error)
                                OutlinedButton(
                                    onClick = { scope.launch { loadTx() } },
                                    modifier = Modifier.fillMaxWidth(),
                                ) { Text("Retry Loading") }
                            }

                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(
                                    onClick = {
                                        if (hasAttachedDoc) {
                                            setResult(
                                                RESULT_OK,
                                                Intent().apply {
                                                    putExtra(RESULT_ACTION, "edit")
                                                    putExtra(RESULT_TX_ID, txId)
                                                },
                                            )
                                        }
                                        finish()
                                    },
                                    enabled = !isSaving && !isUploadingDoc,
                                    modifier = Modifier.weight(1f),
                                ) { Text("Cancel") }

                                Button(
                                    enabled = !isSaving,
                                    onClick = {
                                        val currentTx = tx
                                        if (currentTx == null || selectedAccountId.isBlank()) {
                                            errorText = if (currentTx == null) {
                                                "Tap Retry Loading before confirming."
                                            } else {
                                                "Select an account to confirm."
                                            }
                                            return@Button
                                        }
                                        isSaving = true
                                        savingLabel = if (currentTx.status == "CONFIRMED") "Saving…" else "Confirming…"
                                        errorText = ""
                                        scope.launch {
                                            val result = runCatching {
                                                withContext(Dispatchers.IO) {
                                                    val api = ApiClientFactory.create(applicationContext)
                                                        ?: error("API not configured")
                                                    api.patchExpense(
                                                        txId = currentTx.txId,
                                                        patch = ExpensePatchDto(
                                                            updatedAtIst = currentTx.updatedAtIst,
                                                            accountId = selectedAccountId,
                                                            paymentMode = selectedMode,
                                                            payer = payer,
                                                            category = category,
                                                            merchantCanonical = merchantDisplay.trim().ifBlank { currentTx.merchantCanonical },
                                                            amountNet = amountText.toDoubleOrNull(),
                                                            status = "CONFIRMED",
                                                            applyToMerchant = applyToMerchant,
                                                        ),
                                                    )
                                                }
                                            }
                                            if (result.isSuccess) {
                                                if (notifId != 0) {
                                                    NotificationManagerCompat.from(applicationContext).cancel(notifId)
                                                }
                                                setResult(
                                                    RESULT_OK,
                                                    Intent().apply {
                                                        putExtra(RESULT_ACTION, "edit")
                                                        putExtra(RESULT_TX_ID, currentTx.txId)
                                                    },
                                                )
                                                finish()
                                            } else {
                                                errorText = result.exceptionOrNull()?.message ?: "Update failed"
                                                isSaving = false
                                            }
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                ) {
                                    if (isSaving) {
                                        CircularProgressIndicator(
                                            modifier = Modifier.size(16.dp),
                                            strokeWidth = 2.dp,
                                            color = MaterialTheme.colorScheme.onPrimary,
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text(savingLabel)
                                    } else {
                                        Text(if (tx?.status == "CONFIRMED") "Save Changes" else "Confirm")
                                    }
                                }
                            }

                            tx?.let { currentTx ->
                                val isCurrentlyIgnored = !currentTx.includeInSpend
                                OutlinedButton(
                                    onClick = { showIgnoreDialog = true },
                                    enabled = !isSaving,
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Text(if (isCurrentlyIgnored) "Restore to Totals" else "Ignore")
                                }

                                TextButton(
                                    enabled = !isSaving,
                                    onClick = {
                                        isSaving = true
                                        savingLabel = "Dismissing…"
                                        errorText = ""
                                        scope.launch {
                                            val result = runCatching {
                                                withContext(Dispatchers.IO) {
                                                    val api = ApiClientFactory.create(applicationContext)
                                                        ?: error("API not configured")
                                                    api.patchExpense(
                                                        txId = currentTx.txId,
                                                        patch = ExpensePatchDto(
                                                            updatedAtIst = currentTx.updatedAtIst,
                                                            status = "MERGED_AUTO",
                                                            notes = "Dismissed as non-expense",
                                                        ),
                                                    )
                                                }
                                            }
                                            if (result.isSuccess) {
                                                if (notifId != 0) {
                                                    NotificationManagerCompat.from(applicationContext).cancel(notifId)
                                                }
                                                setResult(
                                                    RESULT_OK,
                                                    Intent().apply {
                                                        putExtra(RESULT_ACTION, "edit")
                                                        putExtra(RESULT_TX_ID, currentTx.txId)
                                                    },
                                                )
                                                finish()
                                            } else {
                                                errorText = result.exceptionOrNull()?.message ?: "Dismiss failed"
                                                isSaving = false
                                            }
                                        }
                                    },
                                    modifier = Modifier.align(Alignment.CenterHorizontally),
                                ) {
                                    Text("Dismiss — Not an Expense")
                                }
                            }
                        }
                    }

                    if (showAttachDialog) {
                        AlertDialog(
                            onDismissRequest = { showAttachDialog = false },
                            title = { Text("Attach Supporting Document") },
                            text = {
                                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text(
                                        text = "Add a receipt photo, bill, or PDF invoice to this transaction for tax record-keeping.",
                                        style = MaterialTheme.typography.bodySmall,
                                    )
                                    Button(
                                        onClick = {
                                            showAttachDialog = false
                                            attachFileLauncher.launch(arrayOf("image/*", "application/pdf"))
                                        },
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Default.FolderOpen,
                                            contentDescription = null,
                                            modifier = Modifier.size(18.dp),
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text("Choose File / Gallery")
                                    }
                                    OutlinedButton(
                                        onClick = {
                                            showAttachDialog = false
                                            runCatching {
                                                val camDir = File(cacheDir, "camera").apply { mkdirs() }
                                                val fname = "doc-${System.currentTimeMillis()}.jpg"
                                                val outFile = File(camDir, fname)
                                                val uri = FileProvider.getUriForFile(
                                                    applicationContext,
                                                    "${packageName}.fileprovider",
                                                    outFile,
                                                )
                                                cameraDocName = fname
                                                cameraDocUri = uri
                                                attachCameraLauncher.launch(uri)
                                            }.onFailure { err ->
                                                errorText = "Could not open camera: ${err.message}"
                                            }
                                        },
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Default.CameraAlt,
                                            contentDescription = null,
                                            modifier = Modifier.size(18.dp),
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text("Take Photo")
                                    }
                                }
                            },
                            confirmButton = {},
                            dismissButton = {
                                TextButton(onClick = { showAttachDialog = false }) { Text("Cancel") }
                            },
                        )
                    }

                    if (showIgnoreDialog && tx != null) {
                        val currentTx = tx!!
                        val willIgnore = currentTx.includeInSpend
                        val targetLabel = merchantDisplay.trim().ifBlank { currentTx.merchantCanonical }
                        fun runIgnore(applyAll: Boolean) {
                            showIgnoreDialog = false
                            isSaving = true
                            savingLabel = if (willIgnore) "Ignoring…" else "Restoring…"
                            errorText = ""
                            scope.launch {
                                val result = runCatching {
                                    withContext(Dispatchers.IO) {
                                        val api = ApiClientFactory.create(applicationContext)
                                            ?: error("API not configured")
                                        api.patchExpense(
                                            txId = currentTx.txId,
                                            patch = ExpensePatchDto(
                                                updatedAtIst = currentTx.updatedAtIst,
                                                includeInSpend = !willIgnore,
                                                applyIgnoreToMerchant = applyAll,
                                            ),
                                        )
                                    }
                                }
                                if (result.isSuccess) {
                                    setResult(
                                        RESULT_OK,
                                        Intent().apply {
                                            putExtra(RESULT_ACTION, "ignore")
                                            putExtra(RESULT_TX_ID, currentTx.txId)
                                            putExtra(RESULT_INCLUDE_IN_SPEND, !willIgnore)
                                            putExtra(RESULT_APPLY_ALL, applyAll)
                                            putExtra(RESULT_MERCHANT, targetLabel)
                                        },
                                    )
                                    finish()
                                } else {
                                    errorText = result.exceptionOrNull()?.message ?: "Update failed"
                                    isSaving = false
                                }
                            }
                        }
                        AlertDialog(
                            onDismissRequest = { showIgnoreDialog = false },
                            title = { Text(if (willIgnore) "Ignore Expense?" else "Restore Expense?") },
                            text = {
                                Text(
                                    if (willIgnore) {
                                        "Ignored expenses stay visible (grayed out) but are excluded from totals. Nothing is deleted — you can restore anytime."
                                    } else {
                                        "Restore this expense (or all from '$targetLabel') back into your totals?"
                                    }
                                )
                            },
                            confirmButton = {
                                Column(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Button(
                                        onClick = { runIgnore(applyAll = false) },
                                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Text(
                                            text = if (willIgnore) "Ignore This" else "Restore This",
                                            textAlign = TextAlign.Center,
                                            modifier = Modifier.fillMaxWidth(),
                                        )
                                    }
                                    OutlinedButton(
                                        onClick = { runIgnore(applyAll = true) },
                                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Text(
                                            text = if (willIgnore) {
                                                "Ignore All Like This\n($targetLabel)"
                                            } else {
                                                "Restore All Like This\n($targetLabel)"
                                            },
                                            textAlign = TextAlign.Center,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.fillMaxWidth(),
                                        )
                                    }
                                    TextButton(
                                        onClick = { showIgnoreDialog = false },
                                        modifier = Modifier.align(Alignment.End),
                                    ) { Text("Cancel") }
                                }
                            },
                        )
                    }
                }
            }
        }
    }
}
