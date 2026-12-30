package com.family.expensetracker.ui.components

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.ReceiptLong
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import com.family.expensetracker.capture.ImageDownscaler
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.worker.IngestUploadWorker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID

private fun resolveUriDisplayName(context: Context, uri: Uri): String? {
    return runCatching {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0) cursor.getString(idx)?.takeIf { it.isNotBlank() } else null
                } else null
            }
    }.getOrNull()
}

@Composable
private fun OptionActionCard(
    icon: ImageVector,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
        ),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.primary,
                modifier = Modifier.size(28.dp),
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(text = title, style = MaterialTheme.typography.titleMedium)
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

/**
 * Unified "+" FAB bottom sheet:
 * - Step 1: Cash Expense vs Add Receipt / Document
 * - Step 2: Choose from Files / Gallery vs Take Photo
 * - Step 3: Confirm note & payer, then downscale, queue, and trigger immediate sync.
 */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun AddExpenseSheet(
    defaultMemberId: String,
    onDismiss: () -> Unit,
    onChooseCash: () -> Unit,
    onUploaded: (count: Int) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var showReceiptSources by remember { mutableStateOf(false) }
    var selectedUris by remember { mutableStateOf<List<Pair<Uri, String>>>(emptyList()) }
    var cameraTempUri by remember { mutableStateOf<Uri?>(null) }
    var cameraFileName by remember { mutableStateOf("") }
    var payer by remember { mutableStateOf(defaultMemberId) }
    var note by remember { mutableStateOf("") }
    var deduplicateUpfront by remember { mutableStateOf(true) }
    var isUploading by remember { mutableStateOf(false) }
    var errorText by remember { mutableStateOf("") }

    val filePickerLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments()
    ) { uris ->
        if (uris.isNotEmpty()) {
            selectedUris = uris.map { uri ->
                uri to (resolveUriDisplayName(context, uri) ?: "receipt")
            }
            errorText = ""
        }
    }

    val takePictureLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.TakePicture()
    ) { success ->
        val uri = cameraTempUri
        if (success && uri != null) {
            selectedUris = listOf(uri to cameraFileName.ifBlank { "camera_receipt.jpg" })
            errorText = ""
        }
    }

    ModalBottomSheet(onDismissRequest = { if (!isUploading) onDismiss() }) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp)
                .imePadding(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when {
                selectedUris.isNotEmpty() -> {
                    Text("Upload Receipt / Document", style = MaterialTheme.typography.headlineSmall)
                    Card(
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                        ),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(
                            modifier = Modifier.padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Text(
                                text = "${selectedUris.size} file(s) ready",
                                style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.primary,
                            )
                            selectedUris.take(3).forEach { (_, name) ->
                                Text(
                                    text = "• $name",
                                    style = MaterialTheme.typography.bodySmall,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            if (selectedUris.size > 3) {
                                Text(
                                    text = "• +${selectedUris.size - 3} more",
                                    style = MaterialTheme.typography.bodySmall,
                                )
                            }
                        }
                    }

                    OutlinedTextField(
                        value = note,
                        onValueChange = { note = it },
                        label = { Text("Optional Note / Merchant Override") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )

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
                                onClick = { payer = id },
                                label = { Text(label) },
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
                                text = "Link to matching SMS",
                                style = MaterialTheme.typography.bodyMedium,
                            )
                            Text(
                                text = "Links document to an existing matching SMS instead of creating a duplicate",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        Switch(
                            checked = deduplicateUpfront,
                            onCheckedChange = { deduplicateUpfront = it },
                        )
                    }

                    if (errorText.isNotBlank()) {
                        Text(
                            text = errorText,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        OutlinedButton(
                            onClick = { selectedUris = emptyList() },
                            enabled = !isUploading,
                            modifier = Modifier.weight(1f),
                        ) { Text("Back") }
                        Button(
                            enabled = !isUploading,
                            onClick = {
                                isUploading = true
                                errorText = ""
                                val itemsToUpload = selectedUris
                                scope.launch {
                                    val res = runCatching {
                                        withContext(Dispatchers.IO) {
                                            val db = AppDatabase.get(context)
                                            val ts = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
                                                .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))
                                            itemsToUpload.forEach { (uri, name) ->
                                                val resolvedMime = context.contentResolver.getType(uri).orEmpty()
                                                val isPdf = resolvedMime.contains("pdf", ignoreCase = true) ||
                                                    name.endsWith(".pdf", ignoreCase = true)
                                                val bytes = if (isPdf) {
                                                    context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                                        ?: error("Could not read PDF file")
                                                } else {
                                                    ImageDownscaler.downscaleToJpegBytes(context, uri)
                                                }
                                                val ext = if (isPdf) "pdf" else "jpg"
                                                val targetFile = File(context.cacheDir, "upload-${UUID.randomUUID()}.$ext")
                                                targetFile.writeBytes(bytes)
                                                db.captureDao().insert(
                                                    PendingCaptureEntity(
                                                        sourceChannel = if (isPdf) "SHARE_PDF" else "SHARE_IMAGE",
                                                        rawText = note.trim(),
                                                        localFilePath = targetFile.absolutePath,
                                                        mimeType = if (isPdf) "application/pdf" else "image/jpeg",
                                                        fileName = name.ifBlank { targetFile.name },
                                                        payerHint = payer,
                                                        noteOverride = note.trim().ifBlank { null },
                                                        timestampIst = ts,
                                                        deduplicateUpfront = deduplicateUpfront,
                                                    )
                                                )
                                            }
                                            IngestUploadWorker.syncNow(context)
                                            itemsToUpload.size
                                        }
                                    }
                                    isUploading = false
                                    res.onSuccess { count ->
                                        onUploaded(count)
                                        onDismiss()
                                    }.onFailure { err ->
                                        errorText = err.message ?: "Failed to queue upload"
                                    }
                                }
                            },
                            modifier = Modifier.weight(1f),
                        ) {
                            if (isUploading) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(16.dp),
                                    strokeWidth = 2.dp,
                                    color = MaterialTheme.colorScheme.onPrimary,
                                )
                                Spacer(Modifier.width(8.dp))
                                Text("Uploading…")
                            } else {
                                Text("Upload Now")
                            }
                        }
                    }
                }

                showReceiptSources -> {
                    Text("Add Receipt / Document", style = MaterialTheme.typography.headlineSmall)
                    Text(
                        text = "Photos with multiple receipts or tickets are automatically split into separate transactions.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    OptionActionCard(
                        icon = Icons.Default.FolderOpen,
                        title = "Choose from Files / Gallery",
                        subtitle = "Select one or more receipt images or PDF invoices",
                        onClick = {
                            filePickerLauncher.launch(arrayOf("image/*", "application/pdf"))
                        },
                    )
                    OptionActionCard(
                        icon = Icons.Default.CameraAlt,
                        title = "Take Photo",
                        subtitle = "Capture a bill or multiple tickets with the camera",
                        onClick = {
                            runCatching {
                                val camDir = File(context.cacheDir, "camera").apply { mkdirs() }
                                val fname = "receipt-${System.currentTimeMillis()}.jpg"
                                val outFile = File(camDir, fname)
                                val uri = FileProvider.getUriForFile(
                                    context,
                                    "${context.packageName}.fileprovider",
                                    outFile,
                                )
                                cameraFileName = fname
                                cameraTempUri = uri
                                takePictureLauncher.launch(uri)
                            }.onFailure { err ->
                                errorText = "Could not open camera: ${err.message}"
                            }
                        },
                    )
                    if (errorText.isNotBlank()) {
                        Text(
                            text = errorText,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                    }
                    TextButton(
                        onClick = { showReceiptSources = false },
                        modifier = Modifier.align(Alignment.End),
                    ) { Text("Back") }
                }

                else -> {
                    Text("Add Business Expense", style = MaterialTheme.typography.headlineSmall)
                    OptionActionCard(
                        icon = Icons.Default.Payments,
                        title = "Cash Expense",
                        subtitle = "Quickly log a cash payment with amount & category",
                        onClick = {
                            onDismiss()
                            onChooseCash()
                        },
                    )
                    OptionActionCard(
                        icon = Icons.Default.ReceiptLong,
                        title = "Add Receipt",
                        subtitle = "Select from files/gallery or take a photo",
                        onClick = { showReceiptSources = true },
                    )
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}
