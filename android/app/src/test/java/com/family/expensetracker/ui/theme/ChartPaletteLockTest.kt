package com.family.expensetracker.ui.theme

import androidx.compose.ui.graphics.Color
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

/**
 * Verifies EGM Table 5.1 locked chart and 3-member series colors never drift or collide.
 */
class ChartPaletteLockTest {

    @Test
    fun lightAndDarkCategoryHexTokensMatchSpec() {
        assertEquals(Color(0xFF1E6091), LightChartPalette.colorForKey("cat_blue"))
        assertEquals(Color(0xFF64B5F6), DarkChartPalette.colorForKey("cat_blue"))

        assertEquals(Color(0xFFC85A32), LightChartPalette.colorForKey("cat_coral"))
        assertEquals(Color(0xFFFF8A65), DarkChartPalette.colorForKey("cat_coral"))

        assertEquals(Color(0xFF2D7D5F), LightChartPalette.colorForKey("cat_emerald"))
        assertEquals(Color(0xFF66BB9A), DarkChartPalette.colorForKey("cat_emerald"))

        assertEquals(Color(0xFF4C56A8), LightChartPalette.colorForKey("cat_indigo"))
        assertEquals(Color(0xFF9FA8DA), DarkChartPalette.colorForKey("cat_indigo"))

        assertEquals(Color(0xFF8E4585), LightChartPalette.colorForKey("cat_plum"))
        assertEquals(Color(0xFFCE93D8), DarkChartPalette.colorForKey("cat_plum"))

        assertEquals(Color(0xFF00796B), LightChartPalette.colorForKey("cat_teal"))
        assertEquals(Color(0xFF4DB6AC), DarkChartPalette.colorForKey("cat_teal"))

        assertEquals(Color(0xFFB27A00), LightChartPalette.colorForKey("cat_ochre"))
        assertEquals(Color(0xFFFFD54F), DarkChartPalette.colorForKey("cat_ochre"))

        assertEquals(Color(0xFF5C6B73), LightChartPalette.colorForKey("cat_slate"))
        assertEquals(Color(0xFFB0BEC5), DarkChartPalette.colorForKey("cat_slate"))
    }

    @Test
    fun threeMemberAndSharedSeriesAreDistinct() {
        val lightSeries = listOf("p1", "p2", "p3", "shared").map { LightChartPalette.colorForMember(it) }
        val darkSeries = listOf("p1", "p2", "p3", "shared").map { DarkChartPalette.colorForMember(it) }
        assertEquals(4, lightSeries.toSet().size)
        assertEquals(4, darkSeries.toSet().size)
        assertNotEquals(LightFinancialColors.pending, LightFinancialColors.synced)
        assertNotEquals(LightFinancialColors.duplicate, LightFinancialColors.error)
    }
}
