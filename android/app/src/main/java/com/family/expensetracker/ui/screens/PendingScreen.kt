package com.family.expensetracker.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import com.family.expensetracker.formatDisplayDateTime
import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.ui.components.formatInr
import com.family.expensetracker.ui.theme.LocalFinancialColors
import com.family.expensetracker.ui.theme.TabularAmountStyle

@Composable
fun PendingScreen(
    pendingItems: List<StagedTransactionDto>,
    queuedOfflineCount: Int,
    syncStatus: String,
    refreshError: String?,
    onSyncNow: () -> Unit,
    onOpenPastSms: () -> Unit,
    onPickAccount: (StagedTransactionDto) -> Unit,
    onDismissNonExpense: (StagedTransactionDto) -> Unit,
    onKeepBoth: (StagedTransactionDto) -> Unit,
    onRefresh: () -> Unit,
) {
    val finColors = LocalFinancialColors.current

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Spacer(Modifier.height(8.dp))
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = if (queuedOfflineCount > 0) {
                        finColors.offline.copy(alpha = 0.14f)
                    } else {
                        MaterialTheme.colorScheme.surfaceContainerLow
                    },
                ),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = if (queuedOfflineCount > 0) {
                            "$queuedOfflineCount queued offline • Status: $syncStatus"
                        } else {
                            "Queue clear • Status: $syncStatus"
                        },
                        style = MaterialTheme.typography.labelMedium,
                        color = if (queuedOfflineCount > 0) {
                            finColors.offline
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = onSyncNow,
                            modifier = Modifier.weight(1f),
                        ) {
                            Icon(Icons.Default.Sync, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Sync Now")
                        }
                        OutlinedButton(
                            onClick = onOpenPastSms,
                            modifier = Modifier.weight(1f),
                        ) {
                            Icon(Icons.Default.History, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Fetch Past SMS")
                        }
                    }
                }
            }
        }

        if (!refreshError.isNullOrBlank()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = finColors.error.copy(alpha = 0.14f),
                    ),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = "Could not load Pending items: $refreshError",
                            style = MaterialTheme.typography.bodyMedium,
                            color = finColors.error,
                        )
                        OutlinedButton(onClick = onRefresh) { Text("Retry") }
                    }
                }
            }
        }

        if (pendingItems.isEmpty() && refreshError.isNullOrBlank()) {
            item {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    ),
                ) {
                    Column(
                        modifier = Modifier.padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("All caught up", style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(4.dp))
                        Text(
                            "No business expenses need account attribution or duplicate review.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Spacer(Modifier.height(12.dp))
                        OutlinedButton(onClick = onRefresh) { Text("Refresh") }
                    }
                }
            }
        } else {
            items(pendingItems, key = { it.txId }) { item ->
                val isDup = item.status == "POSSIBLE_DUP_REVIEW"
                val badgeColor = if (isDup) finColors.duplicate else finColors.pending
                val badgeLabel = if (isDup) "Possible Dup" else "Needs Account"

                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    ),
                ) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .background(badgeColor.copy(alpha = 0.16f))
                                    .padding(horizontal = 8.dp, vertical = 3.dp),
                            ) {
                                Text(
                                    text = badgeLabel,
                                    style = MaterialTheme.typography.labelMedium,
                                    color = badgeColor,
                                )
                            }
                            Text(
                                text = formatInr(item.amountNet),
                                style = TabularAmountStyle,
                            )
                        }
                        Spacer(Modifier.height(8.dp))
                        Text(item.merchantCanonical, style = MaterialTheme.typography.titleMedium)
                        Text(
                            text = "${item.category} • ${formatDisplayDateTime(item.txDatetimeIst)}",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        if (item.notes.isNotBlank()) {
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = item.notes,
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 3,
                            )
                        }
                        if (item.clarificationReason.isNotBlank()) {
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = item.clarificationReason,
                                style = MaterialTheme.typography.labelMedium,
                                color = badgeColor,
                            )
                        }
                        Spacer(Modifier.height(12.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(
                                onClick = { onPickAccount(item) },
                                modifier = Modifier.weight(1f),
                            ) {
                                Text("Pick Account")
                            }
                            if (isDup) {
                                Spacer(Modifier.width(4.dp))
                                OutlinedButton(
                                    onClick = { onKeepBoth(item) },
                                    modifier = Modifier.weight(1f),
                                ) {
                                    Text("Keep Both")
                                }
                            } else {
                                OutlinedButton(
                                    onClick = { onDismissNonExpense(item) },
                                    modifier = Modifier.weight(1f),
                                ) {
                                    Text("Not an Expense")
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
