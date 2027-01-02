package com.family.expensetracker.ui.screens

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.AttachFile
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.family.expensetracker.capture.SmsBackfillScanner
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

fun sortTransactions(
    items: List<StagedTransactionDto>,
    sortBy: String,
    sortDir: String,
): List<StagedTransactionDto> {
    val desc = sortDir.equals("desc", ignoreCase = true)
    val comparator = when (sortBy.lowercase()) {
        "amount" -> compareBy<StagedTransactionDto> {
            if (it.txType == "REFUND") -it.amountNet else it.amountNet
        }.thenBy { parseSortMillis(it.txDatetimeIst) }
        "alpha" -> compareBy<StagedTransactionDto> {
            it.merchantCanonical.trim().lowercase(Locale.ROOT)
        }.thenBy { parseSortMillis(it.txDatetimeIst) }
        else -> compareBy<StagedTransactionDto> { parseSortMillis(it.txDatetimeIst) }
    }
    return items.sortedWith(if (desc) comparator.reversed() else comparator)
}

fun sortDirectionLabel(sortBy: String, sortDir: String): String {
    val desc = sortDir.equals("desc", ignoreCase = true)
    return when (sortBy.lowercase()) {
        "amount" -> if (desc) "High" else "Low"
        "alpha" -> if (desc) "Z–A" else "A–Z"
        else -> if (desc) "Newest" else "Oldest"
    }
}

@Composable
private fun SkeletonBlock(
    modifier: Modifier = Modifier,
    height: Dp = 16.dp,
    alpha: Float = 0.5f,
) {
    Box(
        modifier = modifier
            .height(height)
            .clip(RoundedCornerShape(6.dp))
            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = alpha)),
    )
}

@Composable
private fun SkeletonTransactionCard(alpha: Float) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                SkeletonBlock(Modifier.fillMaxWidth(0.55f), height = 16.dp, alpha = alpha)
                Spacer(Modifier.height(6.dp))
                SkeletonBlock(Modifier.fillMaxWidth(0.75f), height = 12.dp, alpha = alpha)
                Spacer(Modifier.height(6.dp))
                SkeletonBlock(Modifier.fillMaxWidth(0.35f), height = 10.dp, alpha = alpha)
            }
            SkeletonBlock(Modifier.width(72.dp), height = 18.dp, alpha = alpha)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun ActivityScreen(
    summary: SummaryDto?,
    recentItems: List<StagedTransactionDto>,
    accountLabels: Map<String, String> = emptyMap(),
    summaryScope: String = "fy",
    onScopeChange: (String) -> Unit = {},
    customStartDate: String? = null,
    customEndDate: String? = null,
    onCustomRangeChange: (startIso: String, endIso: String) -> Unit = { _, _ -> },
    selectedCategory: String? = null,
    onCategorySelect: (String?) -> Unit = {},
    selectedMember: String? = null,
    onMemberSelect: (String?) -> Unit = {},
    sortBy: String = "date",
    sortDir: String = "desc",
    onSortChange: (String, String) -> Unit = { _, _ -> },
    searchQuery: String = "",
    onSearchQueryChange: (String) -> Unit = {},
    hasMore: Boolean = false,
    isLoadingMore: Boolean = false,
    isLoadingSummary: Boolean = false,
    isLoadingTransactions: Boolean = false,
    onLoadMore: () -> Unit = {},
    onTransactionClick: (StagedTransactionDto) -> Unit = {},
) {
    val finColors = LocalFinancialColors.current
    val listState = rememberLazyListState()
    var showRangePicker by remember { mutableStateOf(false) }
    val shortDateFmt = remember { DateTimeFormatter.ofPattern("dd MMM", Locale.US) }
    val rangeChipLabel = remember(summaryScope, customStartDate, customEndDate) {
        if (summaryScope == "custom" && !customStartDate.isNullOrBlank() && !customEndDate.isNullOrBlank()) {
            val s = runCatching { LocalDate.parse(customStartDate).format(shortDateFmt) }.getOrDefault(customStartDate)
            val e = runCatching { LocalDate.parse(customEndDate).format(shortDateFmt) }.getOrDefault(customEndDate)
            "$s – $e"
        } else {
            "Date Range"
        }
    }
    val pulseTransition = rememberInfiniteTransition(label = "skeleton_pulse")
    val skeletonAlpha by pulseTransition.animateFloat(
        initialValue = 0.35f,
        targetValue = 0.75f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 700),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "skeleton_alpha",
    )
    val selectedMemberName = remember(summary, selectedMember) {
        selectedMember?.let { sel ->
            summary?.byMember?.firstOrNull { it.memberId.equals(sel, ignoreCase = true) }?.displayName
                ?: sel.uppercase()
        }
    }
    val displayedItems = remember(recentItems, selectedCategory, selectedMember, sortBy, sortDir) {
        val knownMembers = setOf("p1", "p2", "p3")
        val filtered = recentItems.filter { tx ->
            val catOk = selectedCategory == null || tx.category.equals(selectedCategory, ignoreCase = true)
            val memOk = when {
                selectedMember == null -> true
                selectedMember.equals("shared", ignoreCase = true) ->
                    tx.payer.lowercase(Locale.ROOT) !in knownMembers
                else -> tx.payer.equals(selectedMember, ignoreCase = true)
            }
            catOk && memOk
        }
        sortTransactions(filtered, sortBy, sortDir)
    }

    val totalKnownCount = remember(summary, selectedCategory, selectedMember, searchQuery, displayedItems.size, hasMore) {
        if (searchQuery.isNotBlank()) {
            return@remember displayedItems.size
        }
        val fromSummary = when {
            selectedCategory != null -> summary?.byCategory?.firstOrNull {
                it.categoryName.equals(selectedCategory, ignoreCase = true)
            }?.txCount
            selectedMember != null -> summary?.byMember?.firstOrNull {
                it.memberId.equals(selectedMember, ignoreCase = true)
            }?.txCount
            else -> summary?.byMember?.sumOf { it.txCount }
        }
        if (fromSummary != null && fromSummary > displayedItems.size) fromSummary else displayedItems.size
    }

    LaunchedEffect(listState, hasMore, isLoadingMore, displayedItems.size) {
        snapshotFlow {
            val layout = listState.layoutInfo
            val lastVisible = layout.visibleItemsInfo.lastOrNull()?.index ?: 0
            val total = layout.totalItemsCount
            total > 0 && lastVisible >= total - 6
        }.collect { nearBottom ->
            if (nearBottom && hasMore && !isLoadingMore) {
                onLoadMore()
            }
        }
    }

    LazyColumn(
        state = listState,
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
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
                FilterChip(
                    selected = summaryScope == "custom",
                    onClick = { showRangePicker = true },
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Default.DateRange,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                    label = { Text(rangeChipLabel) },
                )
            }
            Spacer(Modifier.height(8.dp))
            if (isLoadingSummary) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(8.dp))
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
                    ),
                ) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        SkeletonBlock(Modifier.fillMaxWidth(0.45f), height = 14.dp, alpha = skeletonAlpha)
                        Spacer(Modifier.height(10.dp))
                        SkeletonBlock(Modifier.fillMaxWidth(0.55f), height = 34.dp, alpha = skeletonAlpha)
                        Spacer(Modifier.height(12.dp))
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            SkeletonBlock(Modifier.width(120.dp), height = 12.dp, alpha = skeletonAlpha)
                            SkeletonBlock(Modifier.width(96.dp), height = 12.dp, alpha = skeletonAlpha)
                        }
                    }
                }
            } else {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer,
                    ),
                ) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = buildString {
                                    append("Business Spend (${summary?.period ?: "Current Month"})")
                                    if (selectedMemberName != null) append(" • $selectedMemberName")
                                },
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                                modifier = Modifier.weight(1f),
                            )
                            if (selectedMember != null) {
                                TextButton(onClick = { onMemberSelect(null) }) {
                                    Text(
                                        text = "Show All",
                                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                                    )
                                }
                            }
                        }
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
        }

        item {
            if (isLoadingSummary) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        SkeletonBlock(Modifier.fillMaxWidth(0.5f), height = 18.dp, alpha = skeletonAlpha)
                        Spacer(Modifier.height(14.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(16.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            SkeletonBlock(Modifier.size(120.dp), height = 120.dp, alpha = skeletonAlpha)
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                repeat(4) {
                                    SkeletonBlock(Modifier.fillMaxWidth(), height = 14.dp, alpha = skeletonAlpha)
                                }
                            }
                        }
                    }
                }
            } else {
                CategoryDonutCard(
                    categories = summary?.byCategory.orEmpty(),
                    totalNetInr = summary?.totalNetSpendInr ?: 0.0,
                    selectedCategory = selectedCategory,
                    onCategorySelect = onCategorySelect,
                )
            }
        }

        item {
            if (isLoadingSummary) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        SkeletonBlock(Modifier.fillMaxWidth(0.45f), height = 18.dp, alpha = skeletonAlpha)
                        repeat(3) {
                            SkeletonBlock(Modifier.fillMaxWidth(), height = 16.dp, alpha = skeletonAlpha)
                        }
                    }
                }
            } else {
                MemberSpendBarCard(
                    members = summary?.byMember.orEmpty(),
                    selectedMember = selectedMember,
                    onMemberSelect = onMemberSelect,
                )
            }
        }

        item {
            Column(modifier = Modifier.fillMaxWidth().padding(top = 4.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = buildString {
                            if (selectedCategory != null) {
                                append(selectedCategory.substringBefore(" /"))
                            } else {
                                append("Recent Transactions")
                            }
                            append(" ($totalKnownCount")
                            if (searchQuery.isNotBlank() && hasMore) append("+")
                            append(")")
                        },
                        style = MaterialTheme.typography.titleMedium,
                    )
                    if (selectedCategory != null) {
                        TextButton(onClick = { onCategorySelect(null) }) {
                            Text("Clear Filter")
                        }
                    }
                }
                OutlinedTextField(
                    value = searchQuery,
                    onValueChange = onSearchQueryChange,
                    placeholder = { Text("Search merchant, amount, notes…") },
                    leadingIcon = {
                        Icon(
                            imageVector = Icons.Default.Search,
                            contentDescription = "Search",
                        )
                    },
                    trailingIcon = {
                        if (searchQuery.isNotBlank()) {
                            IconButton(onClick = { onSearchQueryChange("") }) {
                                Icon(
                                    imageVector = Icons.Default.Close,
                                    contentDescription = "Clear search",
                                )
                            }
                        }
                    },
                    singleLine = true,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                )
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    FilterChip(
                        selected = sortBy == "date",
                        onClick = {
                            if (sortBy == "date") {
                                onSortChange("date", if (sortDir == "desc") "asc" else "desc")
                            } else {
                                onSortChange("date", "desc")
                            }
                        },
                        label = { Text("Date") },
                    )
                    FilterChip(
                        selected = sortBy == "amount",
                        onClick = {
                            if (sortBy == "amount") {
                                onSortChange("amount", if (sortDir == "desc") "asc" else "desc")
                            } else {
                                onSortChange("amount", "desc")
                            }
                        },
                        label = { Text("Amount") },
                    )
                    FilterChip(
                        selected = sortBy == "alpha",
                        onClick = {
                            if (sortBy == "alpha") {
                                onSortChange("alpha", if (sortDir == "desc") "asc" else "desc")
                            } else {
                                onSortChange("alpha", "asc")
                            }
                        },
                        label = { Text("A–Z") },
                    )
                    FilterChip(
                        selected = false,
                        onClick = {
                            onSortChange(sortBy, if (sortDir == "desc") "asc" else "desc")
                        },
                        leadingIcon = {
                            Icon(
                                imageVector = if (sortDir == "desc") Icons.Default.ArrowDownward else Icons.Default.ArrowUpward,
                                contentDescription = "Toggle sort direction",
                                modifier = Modifier.size(16.dp),
                            )
                        },
                        label = { Text(sortDirectionLabel(sortBy, sortDir)) },
                    )
                }
            }
        }

        if (isLoadingSummary || isLoadingTransactions) {
            if (!isLoadingSummary) {
                item {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                }
            }
            items(4) {
                SkeletonTransactionCard(alpha = skeletonAlpha)
            }
        } else if (displayedItems.isEmpty()) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = when {
                            searchQuery.isNotBlank() -> "No transactions matching \"$searchQuery\"."
                            selectedCategory != null -> "No transactions found in ${selectedCategory.substringBefore(" /")} for this period."
                            else -> "No transactions synced yet. Configure API URL in Settings or share a receipt."
                        },
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (searchQuery.isNotBlank()) {
                        TextButton(onClick = { onSearchQueryChange("") }) {
                            Text("Clear Search")
                        }
                    }
                }
            }
        } else {
            items(displayedItems, key = { it.txId }) { tx ->
                val isRefund = tx.txType == "REFUND"
                val isIgnored = !tx.includeInSpend
                val amountColor = when {
                    isIgnored -> MaterialTheme.colorScheme.onSurfaceVariant
                    isRefund -> finColors.refund
                    tx.status == "CONFIRMED" -> MaterialTheme.colorScheme.onSurface
                    tx.status == "POSSIBLE_DUP_REVIEW" -> finColors.duplicate
                    else -> finColors.pending
                }
                val dateLabel = formatCardDate(tx.txDatetimeIst)
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .alpha(if (isIgnored) 0.45f else 1f)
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
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                Text(
                                    text = tx.merchantCanonical,
                                    style = MaterialTheme.typography.titleMedium,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f, fill = false),
                                )
                                if (tx.driveFileUrl.isNotBlank()) {
                                    Icon(
                                        imageVector = Icons.Default.AttachFile,
                                        contentDescription = "Has uploaded document",
                                        tint = MaterialTheme.colorScheme.primary,
                                        modifier = Modifier.size(15.dp),
                                    )
                                }
                            }
                            Text(
                                text = buildString {
                                    if (dateLabel.isNotBlank()) append("$dateLabel • ")
                                    append(tx.category.substringBefore(" /"))
                                    append(" • ")
                                    append(tx.payer.uppercase())
                                    if (isIgnored) {
                                        append(if (tx.txType == "TRANSFER_INTERNAL") " • Transfer" else " • Ignored")
                                    }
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
                            style = TabularAmountStyle.copy(
                                textDecoration = if (isIgnored) TextDecoration.LineThrough else TextDecoration.None,
                            ),
                            color = amountColor,
                        )
                    }
                }
            }
        }

        if (displayedItems.isNotEmpty()) {
            item {
                Box(
                    modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    when {
                        isLoadingMore -> {
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(20.dp),
                                    strokeWidth = 2.dp,
                                )
                                Text(
                                    text = "Loading more…",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                        hasMore -> {
                            OutlinedButton(onClick = onLoadMore) {
                                Text("Load More")
                            }
                        }
                        else -> {
                            Text(
                                text = "Showing all ${displayedItems.size} transactions",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }
            }
        }

        item { Spacer(Modifier.height(88.dp)) }
    }

    if (showRangePicker) {
        val today = remember { LocalDate.now(IST_ZONE) }
        val todayMillis = remember { SmsBackfillScanner.localDateToUtcPickerMillis(today) }
        val initialStart = remember(customStartDate) {
            customStartDate?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
                ?.let { SmsBackfillScanner.localDateToUtcPickerMillis(it) }
                ?: SmsBackfillScanner.localDateToUtcPickerMillis(today.minusDays(30))
        }
        val initialEnd = remember(customEndDate) {
            customEndDate?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
                ?.let { SmsBackfillScanner.localDateToUtcPickerMillis(it) }
                ?: todayMillis
        }
        val rangeState = rememberDateRangePickerState(
            initialSelectedStartDateMillis = initialStart,
            initialSelectedEndDateMillis = initialEnd,
            selectableDates = object : SelectableDates {
                override fun isSelectableDate(utcTimeMillis: Long): Boolean {
                    return utcTimeMillis <= todayMillis
                }
            },
        )
        DatePickerDialog(
            onDismissRequest = { showRangePicker = false },
            confirmButton = {
                TextButton(
                    enabled = rangeState.selectedStartDateMillis != null && rangeState.selectedEndDateMillis != null,
                    onClick = {
                        val sMillis = rangeState.selectedStartDateMillis
                        val eMillis = rangeState.selectedEndDateMillis
                        if (sMillis != null && eMillis != null) {
                            val startIso = SmsBackfillScanner.utcPickerMillisToLocalDate(sMillis).toString()
                            val endIso = SmsBackfillScanner.utcPickerMillisToLocalDate(eMillis).toString()
                            onCustomRangeChange(startIso, endIso)
                        }
                        showRangePicker = false
                    },
                ) { Text("Apply") }
            },
            dismissButton = {
                TextButton(onClick = { showRangePicker = false }) { Text("Cancel") }
            },
        ) {
            DateRangePicker(
                state = rangeState,
                title = {
                    Text(
                        text = "Select Date Range",
                        modifier = Modifier.padding(start = 24.dp, top = 16.dp),
                    )
                },
                modifier = Modifier.height(500.dp),
            )
        }
    }
}
