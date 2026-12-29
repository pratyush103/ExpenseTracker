package com.family.expensetracker.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

/**
 * Locked semantic financial status colors.
 * Strictly isolated from Material You dynamic wallpaper hues.
 */
@Immutable
data class FinancialColors(
    val pending: Color,
    val duplicate: Color,
    val synced: Color,
    val refund: Color,
    val offline: Color,
    val error: Color,
)

val LightFinancialColors = FinancialColors(
    pending = Color(0xFFB45309),   // Amber
    duplicate = Color(0xFFC2410C), // Orange
    synced = Color(0xFF15803D),    // Emerald Green
    refund = Color(0xFF047857),    // Emerald Green
    offline = Color(0xFF475569),   // Cool Slate
    error = Color(0xFFB91C1C),     // M3 Error Red
)

val DarkFinancialColors = FinancialColors(
    pending = Color(0xFFFBBF24),
    duplicate = Color(0xFFFB923C),
    synced = Color(0xFF4ADE80),
    refund = Color(0xFF34D399),
    offline = Color(0xFF94A3B8),
    error = Color(0xFFF87171),
)

val LocalFinancialColors = staticCompositionLocalOf { LightFinancialColors }
