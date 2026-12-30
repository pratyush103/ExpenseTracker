package com.family.expensetracker

import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.ui.screens.sortDirectionLabel
import com.family.expensetracker.ui.screens.sortTransactions
import org.junit.Assert.assertEquals
import org.junit.Test

class ActivitySortHelperTest {

    private val sample = listOf(
        StagedTransactionDto(
            txId = "1",
            txDatetimeIst = "2026-12-01 10:00:00",
            merchantCanonical = "Zebra Mart",
            category = "Groceries & Essentials",
            amountNet = 500.0,
            status = "CONFIRMED",
            updatedAtIst = "2026-12-01 10:00:00",
        ),
        StagedTransactionDto(
            txId = "2",
            txDatetimeIst = "2026-12-03 10:00:00",
            merchantCanonical = "Alpha Cafe",
            category = "Dining & Food",
            amountNet = 100.0,
            status = "CONFIRMED",
            updatedAtIst = "2026-12-03 10:00:00",
        ),
        StagedTransactionDto(
            txId = "3",
            txDatetimeIst = "2026-12-02 10:00:00",
            merchantCanonical = "Middle Refund",
            category = "Utilities & Bills",
            amountNet = 250.0,
            txType = "REFUND",
            status = "CONFIRMED",
            updatedAtIst = "2026-12-02 10:00:00",
        ),
    )

    @Test
    fun sortTransactions_handlesDateAmountRefundAndAlpha() {
        assertEquals(listOf("2", "3", "1"), sortTransactions(sample, "date", "desc").map { it.txId })
        assertEquals(listOf("1", "3", "2"), sortTransactions(sample, "date", "asc").map { it.txId })
        assertEquals(listOf("1", "2", "3"), sortTransactions(sample, "amount", "desc").map { it.txId })
        assertEquals(listOf("3", "2", "1"), sortTransactions(sample, "amount", "asc").map { it.txId })
        assertEquals(listOf("2", "3", "1"), sortTransactions(sample, "alpha", "asc").map { it.txId })
        assertEquals(listOf("1", "3", "2"), sortTransactions(sample, "alpha", "desc").map { it.txId })
    }

    @Test
    fun sortDirectionLabel_matchesSortField() {
        assertEquals("Newest", sortDirectionLabel("date", "desc"))
        assertEquals("Oldest", sortDirectionLabel("date", "asc"))
        assertEquals("High", sortDirectionLabel("amount", "desc"))
        assertEquals("Low", sortDirectionLabel("amount", "asc"))
        assertEquals("A–Z", sortDirectionLabel("alpha", "asc"))
        assertEquals("Z–A", sortDirectionLabel("alpha", "desc"))
    }
}
