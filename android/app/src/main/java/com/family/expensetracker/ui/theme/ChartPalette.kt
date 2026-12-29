package com.family.expensetracker.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

/**
 * Locked semantic chart palette matching EGM Table 5.1 & 3-member family business model.
 * HARD RULE: Chart slices, bars, and legend dots NEVER derive from MaterialTheme dynamic colors.
 */
@Immutable
data class ChartPalette(
    val catBlue: Color,
    val catCoral: Color,
    val catEmerald: Color,
    val catIndigo: Color,
    val catPlum: Color,
    val catTeal: Color,
    val catOchre: Color,
    val catSlate: Color,
    val memberP1: Color,     // Pratyush
    val memberP2: Color,     // Utkarsh
    val memberP3: Color,     // Dipashri
    val memberShared: Color, // Shared Business Pool
) {
    fun colorForKey(colorKey: String): Color = when (colorKey) {
        "cat_blue" -> catBlue
        "cat_coral" -> catCoral
        "cat_emerald" -> catEmerald
        "cat_indigo" -> catIndigo
        "cat_plum" -> catPlum
        "cat_teal" -> catTeal
        "cat_ochre" -> catOchre
        "cat_slate" -> catSlate
        else -> catSlate
    }

    fun colorForMember(memberId: String): Color = when (memberId.lowercase()) {
        "p1" -> memberP1
        "p2" -> memberP2
        "p3" -> memberP3
        else -> memberShared
    }
}

val LightChartPalette = ChartPalette(
    catBlue = Color(0xFF1E6091),
    catCoral = Color(0xFFC85A32),
    catEmerald = Color(0xFF2D7D5F),
    catIndigo = Color(0xFF4C56A8),
    catPlum = Color(0xFF8E4585),
    catTeal = Color(0xFF00796B),
    catOchre = Color(0xFFB27A00),
    catSlate = Color(0xFF5C6B73),
    memberP1 = Color(0xFF2B6CB0),
    memberP2 = Color(0xFFB83280),
    memberP3 = Color(0xFF6B46C1),
    memberShared = Color(0xFF2F855A),
)

val DarkChartPalette = ChartPalette(
    catBlue = Color(0xFF64B5F6),
    catCoral = Color(0xFFFF8A65),
    catEmerald = Color(0xFF66BB9A),
    catIndigo = Color(0xFF9FA8DA),
    catPlum = Color(0xFFCE93D8),
    catTeal = Color(0xFF4DB6AC),
    catOchre = Color(0xFFFFD54F),
    catSlate = Color(0xFFB0BEC5),
    memberP1 = Color(0xFF7FB3F0),
    memberP2 = Color(0xFFF08BC4),
    memberP3 = Color(0xFFB794F4),
    memberShared = Color(0xFF68D391),
)

val LocalChartPalette = staticCompositionLocalOf { LightChartPalette }
