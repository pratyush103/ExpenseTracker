package com.family.expensetracker.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.CloudUpload
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.PictureAsPdf
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.remote.UploadHistoryItemDto
import com.family.expensetracker.formatDisplayDateTime
import com.family.expensetracker.ui.components.formatInr
import com.family.expensetracker.ui.theme.TabularAmountStyle

private fun channelLabel(channel: String): String = when (channel.uppercase()) {
    "SHARE_PDF" -> "PDF"
    "SHARE_IMAGE" -> "Image"
    "SHARE_TEXT" -> "Note"
    else -> channel
}

private fun memberLabel(id: String): String = when (id.lowercase()) {
    "p1" -> "Pratyush"
    "p2" -> "Utkarsh"
    "p3" -> "Dipashri"
    "shared" -> "Shared"
    else -> id
}

private fun uploadStatusBadge(status: String, txStatus: String?): Pair<String, Boolean> {
    return when {
        status.equals("FAILED", ignoreCase = true) ||
            status.equals("FAILED_MANUAL", ignoreCase = true) -> "Failed" to true
        status.equals("SKIPPED_EXACT_DUP", ignoreCase = true) -> "Duplicate" to false
        txStatus.equals("PENDING_CLARIFICATION", ignoreCase = true) -> "Needs Account" to false
        txStatus.equals("CONFIRMED", ignoreCase = true) -> "Parsed" to false
        status.equals("PARSED", ignoreCase = true) -> "Parsed" to false
        else -> status.replace('_', ' ') to false
    }
}

@Composable
fun UploadsScreen(
    uploads: List<UploadHistoryItemDto>,
    queuedUploads: List<PendingCaptureEntity>,
    isLoading: Boolean,
    refreshError: String?,
    onSyncNow: () -> Unit,
    onRefresh: () -> Unit,
    onOpenTransaction: (String) -> Unit,
    onOpenUrl: (String) -> Unit,
) {
    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (isLoading && uploads.isEmpty()) {
            item {
                Spacer(Modifier.height(4.dp))
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }
        }

        if (!refreshError.isNullOrBlank()) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                    ),
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = refreshError,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            modifier = Modifier.weight(1f).padding(end = 8.dp),
                        )
                        TextButton(onClick = onRefresh) { Text("Retry") }
                    }
                }
            }
        }

        if (queuedUploads.isNotEmpty()) {
            item {
                Spacer(Modifier.height(4.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "Queued Offline (${queuedUploads.size})",
                        style = MaterialTheme.typography.titleMedium,
                    )
                    TextButton(onClick = onSyncNow) { Text("Sync Now") }
                }
            }
            items(queuedUploads, key = { "q-${it.id}" }) { item ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.secondaryContainer,
                    ),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Default.CloudUpload,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSecondaryContainer,
                        )
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = item.fileName?.takeIf { it.isNotBlank() }
                                    ?: item.noteOverride?.takeIf { it.isNotBlank() }
                                    ?: channelLabel(item.sourceChannel),
                                style = MaterialTheme.typography.titleSmall,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = "${formatDisplayDateTime(item.timestampIst)} • ${channelLabel(item.sourceChannel)} • Retries: ${item.retryCount}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSecondaryContainer.copy(alpha = 0.8f),
                            )
                        }
                    }
                }
            }
        }

        item {
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Past Uploads (${uploads.size})",
                style = MaterialTheme.typography.titleMedium,
            )
        }

        if (!isLoading && uploads.isEmpty() && queuedUploads.isEmpty()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    ),
                ) {
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Default.Description,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.size(32.dp),
                        )
                        Text(
                            text = "No uploaded bills or PDFs yet",
                            style = MaterialTheme.typography.titleSmall,
                        )
                        Text(
                            text = "Share any receipt photo, restaurant bill, or PDF invoice to Expense Tracker to see its parsing status and linked entry here.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        } else {
            items(uploads, key = { it.rawEventId }) { upload ->
                val (badgeLabel, isError) = uploadStatusBadge(upload.status, upload.txStatus)
                val icon = when (upload.sourceChannel.uppercase()) {
                    "SHARE_PDF" -> Icons.Default.PictureAsPdf
                    "SHARE_IMAGE" -> Icons.Default.Image
                    else -> Icons.Default.Description
                }
                val linkedList = upload.linkedTransactions
                val isMultiTx = linkedList.size > 1
                val displayTotal = upload.totalAmountNet ?: upload.amountNet
                val title = when {
                    isMultiTx -> "${upload.merchantCanonical ?: channelLabel(upload.sourceChannel)} (${linkedList.size} items)"
                    !upload.merchantCanonical.isNullOrBlank() -> upload.merchantCanonical
                    upload.fileName.isNotBlank() -> upload.fileName
                    upload.rawText.trim().isNotBlank() -> upload.rawText.trim().take(48)
                    else -> "${channelLabel(upload.sourceChannel)} Upload"
                }

                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(
                            if (!isMultiTx && !upload.txId.isNullOrBlank()) {
                                Modifier.clickable { onOpenTransaction(upload.txId) }
                            } else {
                                Modifier
                            }
                        ),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    ),
                ) {
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Icon(
                                imageVector = icon,
                                contentDescription = null,
                                tint = if (isError) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(22.dp),
                            )
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = title,
                                    style = MaterialTheme.typography.titleMedium,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(
                                    text = buildString {
                                        append(formatDisplayDateTime(upload.receivedAtIst))
                                        append(" • ")
                                        append(channelLabel(upload.sourceChannel))
                                        append(" • ")
                                        append(memberLabel(upload.loggedBy))
                                    },
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            if (displayTotal != null) {
                                Text(
                                    text = formatInr(displayTotal),
                                    style = TabularAmountStyle,
                                    color = MaterialTheme.colorScheme.onSurface,
                                )
                            }
                        }

                        if (isMultiTx) {
                            HorizontalDivider(
                                color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.45f),
                            )
                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                linkedList.forEach { linked ->
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { onOpenTransaction(linked.txId) }
                                            .padding(vertical = 4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                    ) {
                                        Text(
                                            text = "• ${linked.merchantCanonical}",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurface,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.weight(1f).padding(end = 8.dp),
                                        )
                                        Text(
                                            text = formatInr(linked.amountNet),
                                            style = MaterialTheme.typography.labelMedium,
                                            fontWeight = FontWeight.Medium,
                                            color = MaterialTheme.colorScheme.primary,
                                        )
                                    }
                                }
                            }
                        }

                        if (upload.fileName.isNotBlank() && upload.fileName != title) {
                            Text(
                                text = upload.fileName,
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.85f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }

                        if (isError && upload.errorMessage.isNotBlank()) {
                            Text(
                                text = upload.errorMessage,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.error,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Surface(
                                shape = RoundedCornerShape(50),
                                color = when {
                                    isError -> MaterialTheme.colorScheme.errorContainer
                                    badgeLabel == "Needs Account" -> MaterialTheme.colorScheme.tertiaryContainer
                                    badgeLabel == "Duplicate" -> MaterialTheme.colorScheme.surfaceContainerHighest
                                    else -> MaterialTheme.colorScheme.primaryContainer
                                },
                            ) {
                                Text(
                                    text = badgeLabel,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.SemiBold,
                                    color = when {
                                        isError -> MaterialTheme.colorScheme.onErrorContainer
                                        badgeLabel == "Needs Account" -> MaterialTheme.colorScheme.onTertiaryContainer
                                        badgeLabel == "Duplicate" -> MaterialTheme.colorScheme.onSurfaceVariant
                                        else -> MaterialTheme.colorScheme.onPrimaryContainer
                                    },
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp),
                                )
                            }
                            if (upload.driveFileUrl.isNotBlank()) {
                                OutlinedButton(
                                    onClick = { onOpenUrl(upload.driveFileUrl) },
                                ) {
                                    Icon(
                                        imageVector = Icons.AutoMirrored.Filled.OpenInNew,
                                        contentDescription = null,
                                        modifier = Modifier.size(14.dp),
                                    )
                                    Spacer(Modifier.size(6.dp))
                                    Text("View Document", style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        }
                    }
                }
            }
        }

        item { Spacer(Modifier.height(88.dp)) }
    }
}
