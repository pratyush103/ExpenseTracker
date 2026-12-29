package com.family.expensetracker.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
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
import androidx.compose.ui.unit.dp
import com.family.expensetracker.data.remote.CategoryRollupDto
import com.family.expensetracker.data.remote.MemberRollupDto
import com.family.expensetracker.ui.theme.LocalChartPalette
import com.family.expensetracker.ui.theme.TabularAmountStyle
import com.family.expensetracker.ui.theme.TabularCaptionStyle
import java.util.Locale
import kotlin.math.max

fun formatInr(amount: Double): String {
    val sign = if (amount < 0) "-" else ""
    return String.format(Locale.US, "%s₹%,.2f", sign, kotlin.math.abs(amount))
}

@Composable
fun CategoryDonutCard(
    categories: List<CategoryRollupDto>,
    totalNetInr: Double,
    modifier: Modifier = Modifier,
) {
    val palette = LocalChartPalette.current
    val positive = categories.filter { it.netSpendInr > 0 }
    val sumPositive = max(positive.sumOf { it.netSpendInr }, 0.01)

    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Category Breakdown (Locked Colors)",
                style = MaterialTheme.typography.titleMedium,
            )
            Spacer(Modifier.height(12.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Box(contentAlignment = Alignment.Center, modifier = Modifier.size(116.dp)) {
                    Canvas(modifier = Modifier.size(104.dp)) {
                        val stroke = Stroke(width = 18.dp.toPx(), cap = StrokeCap.Butt)
                        if (positive.isEmpty()) {
                            drawArc(
                                color = palette.catSlate.copy(alpha = 0.25f),
                                startAngle = 0f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = stroke,
                            )
                        } else {
                            var startAngle = -90f
                            positive.forEach { cat ->
                                val sweep = ((cat.netSpendInr / sumPositive) * 360.0).toFloat()
                                drawArc(
                                    color = palette.colorForKey(cat.colorKey),
                                    startAngle = startAngle,
                                    sweepAngle = sweep,
                                    useCenter = false,
                                    topLeft = Offset.Zero,
                                    size = Size(size.width, size.height),
                                    style = stroke,
                                )
                                startAngle += sweep
                            }
                        }
                    }
                    Text(
                        text = formatInr(totalNetInr).replace(".00", ""),
                        style = TabularCaptionStyle,
                    )
                }

                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (categories.isEmpty()) {
                        Text(
                            text = "No confirmed business spend yet",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        categories.take(6).forEach { cat ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(10.dp)
                                        .clip(CircleShape)
                                        .background(palette.colorForKey(cat.colorKey)),
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    text = cat.categoryName.substringBefore(" /"),
                                    style = MaterialTheme.typography.labelMedium,
                                    modifier = Modifier.weight(1f),
                                    maxLines = 1,
                                )
                                Text(
                                    text = formatInr(cat.netSpendInr).replace(".00", ""),
                                    style = TabularCaptionStyle,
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
    modifier: Modifier = Modifier,
) {
    val palette = LocalChartPalette.current
    val maxSpend = max(members.maxOfOrNull { it.netSpendInr } ?: 0.0, 1.0)

    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                text = "Business Spend by Member",
                style = MaterialTheme.typography.titleMedium,
            )
            members.forEach { member ->
                val fraction = (member.netSpendInr / maxSpend).coerceIn(0.0, 1.0).toFloat()
                val color = palette.colorForMember(member.memberId)
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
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
                                style = MaterialTheme.typography.labelMedium,
                            )
                        }
                        Text(
                            text = formatInr(member.netSpendInr),
                            style = TabularAmountStyle.copy(fontSize = MaterialTheme.typography.labelMedium.fontSize),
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
