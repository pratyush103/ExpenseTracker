package com.family.expensetracker.ui.screens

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
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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

@Composable
fun ActivityScreen(
    summary: SummaryDto?,
    recentItems: List<StagedTransactionDto>,
    summaryScope: String = "fy",
    onScopeChange: (String) -> Unit = {},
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
            )
        }

        item {
            MemberSpendBarCard(
                members = summary?.byMember.orEmpty(),
            )
        }

        item {
            Text(
                text = "Recent Transactions",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(top = 4.dp),
            )
        }

        if (recentItems.isEmpty()) {
            item {
                Text(
                    text = "No transactions synced yet. Configure API URL in Settings or share a receipt.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        } else {
            items(recentItems, key = { it.txId }) { tx ->
                val isRefund = tx.txType == "REFUND"
                val amountColor = when {
                    isRefund -> finColors.refund
                    tx.status == "CONFIRMED" -> MaterialTheme.colorScheme.onSurface
                    tx.status == "POSSIBLE_DUP_REVIEW" -> finColors.duplicate
                    else -> finColors.pending
                }
                Card(
                    modifier = Modifier.fillMaxWidth(),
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
                        Column(modifier = Modifier.weight(1f)) {
                            Text(tx.merchantCanonical, style = MaterialTheme.typography.titleMedium)
                            Text(
                                text = "${tx.category.substringBefore(" /")} • ${tx.payer.uppercase()} • ${tx.accountId ?: "Unassigned"}",
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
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
