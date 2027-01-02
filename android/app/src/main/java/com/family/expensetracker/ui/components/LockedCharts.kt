package com.family.expensetracker.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.family.expensetracker.data.remote.CategoryRollupDto
import com.family.expensetracker.data.remote.MemberRollupDto
import com.family.expensetracker.ui.theme.LocalChartPalette
import com.family.expensetracker.ui.theme.TabularAmountStyle
import com.family.expensetracker.ui.theme.TabularCaptionStyle
import java.util.Locale
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.max

fun formatInr(amount: Double): String {
    val sign = if (amount < 0) "-" else ""
    return String.format(Locale.US, "%s₹%,.2f", sign, kotlin.math.abs(amount))
}

@Composable
fun CategoryDonutCard(
    categories: List<CategoryRollupDto>,
    totalNetInr: Double,
    selectedCategory: String? = null,
    onCategorySelect: (String?) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val palette = LocalChartPalette.current
    val positive = categories.filter { it.netSpendInr > 0 }
    val sumPositive = max(positive.sumOf { it.netSpendInr }, 0.01)
    val selectedRollup = selectedCategory?.let { sel ->
        categories.firstOrNull { it.categoryName.equals(sel, ignoreCase = true) }
    }

    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Category Breakdown (Locked Colors)",
                style = MaterialTheme.typography.titleMedium,
            )
            Text(
                text = if (selectedCategory != null) {
                    "Filtering: ${selectedCategory.substringBefore(" /")} • tap again to clear"
                } else {
                    "Tap a slice or category to filter transactions"
                },
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(12.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Box(contentAlignment = Alignment.Center, modifier = Modifier.size(128.dp)) {
                    Canvas(
                        modifier = Modifier
                            .size(116.dp)
                            .pointerInput(positive, selectedCategory) {
                                detectTapGestures { offset ->
                                    if (positive.isEmpty()) return@detectTapGestures
                                    val cx = size.width / 2f
                                    val cy = size.height / 2f
                                    val dx = offset.x - cx
                                    val dy = offset.y - cy
                                    val dist = hypot(dx, dy)
                                    val outerRadius = size.width / 2f
                                    val strokePx = 24.dp.toPx()
                                    val innerRadius = outerRadius - strokePx * 1.25f

                                    if (dist < innerRadius) {
                                        onCategorySelect(null)
                                        return@detectTapGestures
                                    }
                                    if (dist <= outerRadius + 8.dp.toPx()) {
                                        val angle = ((Math.toDegrees(atan2(dy.toDouble(), dx.toDouble())).toFloat() + 90f + 360f) % 360f)
                                        var cumulative = 0f
                                        for (cat in positive) {
                                            val sweep = ((cat.netSpendInr / sumPositive) * 360.0).toFloat()
                                            if (angle in cumulative..(cumulative + sweep)) {
                                                val next = if (selectedCategory.equals(cat.categoryName, ignoreCase = true)) {
                                                    null
                                                } else {
                                                    cat.categoryName
                                                }
                                                onCategorySelect(next)
                                                return@detectTapGestures
                                            }
                                            cumulative += sweep
                                        }
                                    }
                                }
                            },
                    ) {
                        val defaultStroke = Stroke(width = 18.dp.toPx(), cap = StrokeCap.Butt)
                        if (positive.isEmpty()) {
                            drawArc(
                                color = palette.catSlate.copy(alpha = 0.25f),
                                startAngle = 0f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = defaultStroke,
                            )
                        } else {
                            var startAngle = -90f
                            positive.forEach { cat ->
                                val sweep = ((cat.netSpendInr / sumPositive) * 360.0).toFloat()
                                val isSelected = selectedCategory != null &&
                                    selectedCategory.equals(cat.categoryName, ignoreCase = true)
                                val alpha = when {
                                    selectedCategory == null -> 1f
                                    isSelected -> 1f
                                    else -> 0.22f
                                }
                                val strokeWidth = when {
                                    selectedCategory == null -> 18.dp.toPx()
                                    isSelected -> 23.dp.toPx()
                                    else -> 15.dp.toPx()
                                }
                                drawArc(
                                    color = palette.colorForKey(cat.colorKey).copy(alpha = alpha),
                                    startAngle = startAngle,
                                    sweepAngle = sweep,
                                    useCenter = false,
                                    topLeft = Offset.Zero,
                                    size = Size(size.width, size.height),
                                    style = Stroke(width = strokeWidth, cap = StrokeCap.Butt),
                                )
                                startAngle += sweep
                            }
                        }
                    }
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            text = formatInr(selectedRollup?.netSpendInr ?: totalNetInr).replace(".00", ""),
                            style = TabularCaptionStyle.copy(fontWeight = FontWeight.SemiBold),
                            textAlign = TextAlign.Center,
                        )
                        if (selectedCategory != null) {
                            Text(
                                text = "Tap to clear",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }

                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    if (categories.isEmpty()) {
                        Text(
                            text = "No confirmed business spend yet",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        categories.forEach { cat ->
                            val isSelected = selectedCategory != null &&
                                selectedCategory.equals(cat.categoryName, ignoreCase = true)
                            val rowAlpha = when {
                                selectedCategory == null -> 1f
                                isSelected -> 1f
                                else -> 0.35f
                            }
                            val catColor = palette.colorForKey(cat.colorKey)
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(if (isSelected) catColor.copy(alpha = 0.16f) else MaterialTheme.colorScheme.surfaceContainerLow)
                                    .clickable {
                                        onCategorySelect(if (isSelected) null else cat.categoryName)
                                    }
                                    .padding(horizontal = 6.dp, vertical = 5.dp)
                                    .graphicsLayer { alpha = rowAlpha },
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(10.dp)
                                        .clip(CircleShape)
                                        .background(catColor),
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    text = cat.categoryName.substringBefore(" /"),
                                    style = MaterialTheme.typography.labelMedium.copy(
                                        fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                                    ),
                                    modifier = Modifier.weight(1f),
                                    maxLines = 1,
                                )
                                Text(
                                    text = formatInr(cat.netSpendInr).replace(".00", ""),
                                    style = TabularCaptionStyle.copy(
                                        fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                                    ),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun MemberSpendBarCard(
    members: List<MemberRollupDto>,
    selectedMember: String? = null,
    onMemberSelect: (String?) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val palette = LocalChartPalette.current
    val maxSpend = max(members.maxOfOrNull { it.netSpendInr } ?: 0.0, 1.0)
    val selectedName = selectedMember?.let { sel ->
        members.firstOrNull { it.memberId.equals(sel, ignoreCase = true) }?.displayName ?: sel.uppercase()
    }

    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Column {
                Text(
                    text = "Business Spend by Member",
                    style = MaterialTheme.typography.titleMedium,
                )
                Text(
                    text = if (selectedName != null) {
                        "Filtering: $selectedName • tap again to show all"
                    } else {
                        "Tap a member to filter totals, categories & transactions"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            members.forEach { member ->
                val isSelected = selectedMember != null &&
                    selectedMember.equals(member.memberId, ignoreCase = true)
                val rowAlpha = when {
                    selectedMember == null -> 1f
                    isSelected -> 1f
                    else -> 0.35f
                }
                val fraction = (member.netSpendInr / maxSpend).coerceIn(0.0, 1.0).toFloat()
                val color = palette.colorForMember(member.memberId)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(
                            if (isSelected) color.copy(alpha = 0.14f)
                            else MaterialTheme.colorScheme.surfaceContainerLow,
                        )
                        .clickable {
                            onMemberSelect(if (isSelected) null else member.memberId)
                        }
                        .padding(horizontal = 8.dp, vertical = 6.dp)
                        .graphicsLayer { alpha = rowAlpha },
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(
                                modifier = Modifier
                                    .size(9.dp)
                                    .clip(CircleShape)
                                    .background(color),
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                text = "${member.displayName} (${member.txCount})",
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                                ),
                            )
                        }
                        Text(
                            text = formatInr(member.netSpendInr),
                            style = TabularAmountStyle.copy(
                                fontSize = MaterialTheme.typography.labelMedium.fontSize,
                                fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Normal,
                            ),
                        )
                    }
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(8.dp)
                            .clip(RoundedCornerShape(4.dp))
                            .background(MaterialTheme.colorScheme.surfaceContainerHighest),
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(fraction = fraction)
                                .height(8.dp)
                                .clip(RoundedCornerShape(4.dp))
                                .background(color),
                        )
                    }
                }
            }
        }
    }
}
