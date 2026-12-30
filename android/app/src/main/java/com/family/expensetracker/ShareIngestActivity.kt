package com.family.expensetracker

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.family.expensetracker.capture.ImageDownscaler
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.worker.IngestUploadWorker
import com.family.expensetracker.ui.theme.ExpenseTrackerTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID

/**
 * Translucent Share Sheet overlay handling ACTION_SEND & ACTION_SEND_MULTIPLE (images, PDFs, notes).
 * Downscales images client-side (<= 2048 px long edge, JPEG ~85%) before queueing via WorkManager.
 */
class ShareIngestActivity : ComponentActivity() {

    @OptIn(ExperimentalLayoutApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = SecurePrefs(applicationContext)
        val sharedUris = extractUris(intent)
        val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
        val mime = intent.type.orEmpty()

        setContent {
            ExpenseTrackerTheme(dynamicColor = prefs.dynamicColorEnabled) {
                val scope = rememberCoroutineScope()
                var payer by remember { mutableStateOf(prefs.activeMemberId) }
                var note by remember { mutableStateOf(sharedText) }
                var deduplicateUpfront by remember { mutableStateOf(true) }
                var statusText by remember {
                    mutableStateOf(
                        if (sharedUris.isNotEmpty()) "${sharedUris.size} file(s) ready to upload"
                        else "Text note ready to upload"
                    )
                }

                Box(
                    modifier = Modifier.fillMaxSize().padding(20.dp).imePadding(),
                    contentAlignment = Alignment.BottomCenter,
                ) {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier.padding(20.dp),
                            verticalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Text("Log Business Expense", style = MaterialTheme.typography.headlineSmall)
                            Text(statusText, style = MaterialTheme.typography.labelMedium)

                            OutlinedTextField(
                                value = note,
                                onValueChange = { note = it },
                                label = { Text("Optional Note / Merchant Override") },
                                modifier = Modifier.fillMaxWidth(),
                            )

                            Text("Payer", style = MaterialTheme.typography.labelMedium)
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

                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(
                                    onClick = { finish() },
                                    modifier = Modifier.weight(1f),
                                ) { Text("Cancel") }

                                Button(
                                    onClick = {
                                        statusText = "Queueing..."
                                        scope.launch {
                                            withContext(Dispatchers.IO) {
                                                val db = AppDatabase.get(applicationContext)
                                                val ts = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
                                                    .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))

                                                if (sharedUris.isEmpty()) {
                                                    db.captureDao().insert(
                                                        PendingCaptureEntity(
                                                            sourceChannel = "SHARE_TEXT",
                                                            rawText = note,
                                                            payerHint = payer,
                                                            noteOverride = note.ifBlank { null },
                                                            timestampIst = ts,
                                                            deduplicateUpfront = deduplicateUpfront,
                                                        )
                                                    )
                                                } else {
                                                    sharedUris.forEach { uri ->
                                                        val resolvedMime = contentResolver.getType(uri) ?: mime
                                                        val isPdf = resolvedMime.contains("pdf", ignoreCase = true)
                                                        val bytes = if (isPdf) {
                                                            contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                                                ?: ByteArray(0)
                                                        } else {
                                                            ImageDownscaler.downscaleToJpegBytes(applicationContext, uri)
                                                        }
                                                        val ext = if (isPdf) "pdf" else "jpg"
                                                        val targetFile = File(cacheDir, "share-${UUID.randomUUID()}.$ext")
                                                        targetFile.writeBytes(bytes)
                                                        val displayName = resolveDisplayName(uri) ?: targetFile.name
                                                        db.captureDao().insert(
                                                            PendingCaptureEntity(
                                                                sourceChannel = if (isPdf) "SHARE_PDF" else "SHARE_IMAGE",
                                                                rawText = note,
                                                                localFilePath = targetFile.absolutePath,
                                                                mimeType = if (isPdf) "application/pdf" else "image/jpeg",
                                                                fileName = displayName,
                                                                payerHint = payer,
                                                                noteOverride = note.ifBlank { null },
                                                                timestampIst = ts,
                                                                deduplicateUpfront = deduplicateUpfront,
                                                            )
                                                        )
                                                    }
                                                }
                                                IngestUploadWorker.enqueue(applicationContext)
                                            }
                                            finish()
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                ) { Text("Upload") }
                            }
                        }
                    }
                }
            }
        }
    }

    private fun resolveDisplayName(uri: Uri): String? {
        return runCatching {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
                ?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (idx >= 0) cursor.getString(idx)?.takeIf { it.isNotBlank() } else null
                    } else null
                }
        }.getOrNull()
    }

    private fun extractUris(intent: Intent): List<Uri> {
        return when (intent.action) {
            Intent.ACTION_SEND -> {
                val uri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_STREAM)
                }
                listOfNotNull(uri)
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM).orEmpty()
                }
            }
            else -> emptyList()
        }
    }
}
