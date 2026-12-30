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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.data.remote.SummaryDto
import com.family.expensetracker.ui.components.CategoryDonutCard
import com.family.expensetracker.ui.components.MemberSpendBarCard
import com.family.expensetracker.ui.components.formatInr
import com.family.expensetracker.ui.theme.LocalFinancialColors
import com.family.expensetracker.ui.theme.TabularAmountStyle
import com.family.expensetracker.ui.theme.TabularCaptionStyle
import com.family.expensetracker.ui.theme.TabularHeroStyle
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private val IST_ZONE: ZoneId = ZoneId.of("Asia/Kolkata")
private val DATE_TIME_OUT: DateTimeFormatter = DateTimeFormatter.ofPattern("dd MMM yyyy, HH:mm", Locale.US)
private val DATE_ONLY_OUT: DateTimeFormatter = DateTimeFormatter.ofPattern("dd MMM yyyy", Locale.US)
private val PARSE_FORMATS: List<DateTimeFormatter> = listOf(
    DateTimeFormatter.ofPattern("yyyy-MM-dd H:mm:ss"),
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"),
    DateTimeFormatter.ofPattern("yyyy-MM-dd H:mm"),
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm"),
)

private fun parseTxDateTime(ts: String): LocalDateTime? {
    val clean = ts.trim()
    if (clean.isEmpty()) return null
    for (fmt in PARSE_FORMATS) {
        runCatching { return LocalDateTime.parse(clean, fmt) }
    }
    runCatching { return LocalDate.parse(clean.take(10)).atStartOfDay() }
    return null
}

private fun parseSortMillis(ts: String): Long {
    return parseTxDateTime(ts)?.atZone(IST_ZONE)?.toInstant()?.toEpochMilli() ?: 0L
}

private fun formatCardDate(ts: String): String {
    val dt = parseTxDateTime(ts) ?: return ts.trim()
    return if (dt.hour == 0 && dt.minute == 0 && dt.second == 0) {
        dt.format(DATE_ONLY_OUT)
    } else {
        dt.format(DATE_TIME_OUT)
    }
}

@Composable
fun ActivityScreen(
    summary: SummaryDto?,
    recentItems: List<StagedTransactionDto>,
    accountLabels: Map<String, String> = emptyMap(),
    summaryScope: String = "fy",
    onScopeChange: (String) -> Unit = {},
    selectedCategory: String? = null,
    onCategorySelect: (String?) -> Unit = {},
    onTransactionClick: (StagedTransactionDto) -> Unit = {},
) {
    val finColors = LocalFinancialColors.current
    val displayedItems = remember(recentItems, selectedCategory) {
        recentItems
            .filter { selectedCategory == null || it.category.equals(selectedCategory, ignoreCase = true) }
            .sortedByDescending { parseSortMillis(it.txDatetimeIst) }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(
                    selected = summaryScope == "fy",
                    onClick = { onScopeChange("fy") },
                    label = { Text("Full Tax Year (FY)") },
                )
                FilterChip(
                    selected = summaryScope == "month",
                    onClick = { onScopeChange("month") },
                    label = { Text("This Month") },
                )
            }
            Spacer(Modifier.height(8.dp))
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.primaryContainer,
                ),
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "Business Spend (${summary?.period ?: "Current Month"})",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = formatInr(summary?.totalNetSpendInr ?: 0.0),
                        style = TabularHeroStyle,
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = "Subtotal: ${formatInr(summary?.totalSubtotalInr ?: 0.0)}",
                            style = TabularCaptionStyle,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                        Text(
                            text = "GST/Tax: ${formatInr(summary?.totalTaxInr ?: 0.0)}",
                            style = TabularCaptionStyle,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                    }
                    summary?.indianFy?.let { fy ->
                        Spacer(Modifier.height(4.dp))
                        Text(
                            text = "Indian Tax Year: $fy",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.85f),
                        )
                    }
                }
            }
        }

        item {
            CategoryDonutCard(
                categories = summary?.byCategory.orEmpty(),
                totalNetInr = summary?.totalNetSpendInr ?: 0.0,
                selectedCategory = selectedCategory,
                onCategorySelect = onCategorySelect,
            )
        }

        item {
            MemberSpendBarCard(
                members = summary?.byMember.orEmpty(),
            )
        }

        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 4.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = if (selectedCategory != null) {
                        "${selectedCategory.substringBefore(" /")} (${displayedItems.size})"
                    } else {
                        "Recent Transactions (${displayedItems.size})"
                    },
                    style = MaterialTheme.typography.titleMedium,
                )
                if (selectedCategory != null) {
                    TextButton(onClick = { onCategorySelect(null) }) {
                        Text("Clear Filter")
                    }
                }
            }
        }

        if (displayedItems.isEmpty()) {
            item {
                Text(
                    text = if (selectedCategory != null) {
                        "No transactions found in ${selectedCategory.substringBefore(" /")} for this period."
                    } else {
                        "No transactions synced yet. Configure API URL in Settings or share a receipt."
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        } else {
            items(displayedItems, key = { it.txId }) { tx ->
                val isRefund = tx.txType == "REFUND"
                val amountColor = when {
                    isRefund -> finColors.refund
                    tx.status == "CONFIRMED" -> MaterialTheme.colorScheme.onSurface
                    tx.status == "POSSIBLE_DUP_REVIEW" -> finColors.duplicate
                    else -> finColors.pending
                }
                val dateLabel = formatCardDate(tx.txDatetimeIst)
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onTransactionClick(tx) },
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                    ),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                            Text(
                                text = tx.merchantCanonical,
                                style = MaterialTheme.typography.titleMedium,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = buildString {
                                    if (dateLabel.isNotBlank()) append("$dateLabel • ")
                                    append(tx.category.substringBefore(" /"))
                                    append(" • ")
                                    append(tx.payer.uppercase())
                                },
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = tx.accountId?.let { accountLabels[it] ?: it } ?: "Unassigned",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.8f),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        Text(
                            text = formatInr(if (isRefund) -tx.amountNet else tx.amountNet),
                            style = TabularAmountStyle,
                            color = amountColor,
                        )
                    }
                }
            }
        }

        item { Spacer(Modifier.height(88.dp)) }
    }
}
