package com.family.expensetracker.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZonedDateTime

class SmsBackfillScannerTest {

    @Test
    fun indianFyStartDateHandlesPreAndPostApril() {
        assertEquals(
            LocalDate.of(2026, 4, 1),
            SmsBackfillScanner.currentIndianFyStartDate(LocalDate.of(2026, 12, 29)),
        )
        assertEquals(
            LocalDate.of(2026, 4, 1),
            SmsBackfillScanner.currentIndianFyStartDate(LocalDate.of(2027, 2, 15)),
        )
    }

    @Test
    fun startOfDayIstRoundTripsToMidnightIst() {
        val date = LocalDate.of(2026, 12, 1)
        val millis = SmsBackfillScanner.startOfDayIstMillis(date)
        assertEquals("2026-12-01 00:00:00", SmsBackfillScanner.formatEpochToIst(millis))
    }

    @Test
    fun filtersByHorizonPrivacyAndMinuteDeduplication() {
        val cutoff = SmsBackfillScanner.startOfDayIstMillis(LocalDate.of(2026, 12, 20))
        val validTs1 = ZonedDateTime.of(2026, 12, 24, 9, 3, 12, 0, SmsBackfillScanner.IST_ZONE)
            .toInstant().toEpochMilli()
        val validTs1DupSameMin = ZonedDateTime.of(2026, 12, 24, 9, 3, 48, 0, SmsBackfillScanner.IST_ZONE)
            .toInstant().toEpochMilli()
        val validTsOld = ZonedDateTime.of(2026, 12, 10, 12, 0, 0, 0, SmsBackfillScanner.IST_ZONE)
            .toInstant().toEpochMilli()
        val validTs2 = ZonedDateTime.of(2026, 12, 27, 21, 8, 5, 0, SmsBackfillScanner.IST_ZONE)
            .toInstant().toEpochMilli()

        val fastagBody = "Alert: Rs.240.00 deducted at Khalapur Toll Plaza for FASTag tag 2CA0. Avl Bal Rs.166.50."
        val royalChinaBody = "Rs.1806.00 debited via UPI from A/c XX1234 at ROYAL CHINA on 27-12-2026."

        val messages = listOf(
            // Older than horizon -> excluded
            SmsBackfillScanner.RawSmsMessage("VM-IDFCFB", fastagBody, validTsOld),
            // Valid business SMS #1 -> kept
            SmsBackfillScanner.RawSmsMessage("VM-IDFCFB", fastagBody, validTs1),
            // Duplicate in same minute -> deduplicated
            SmsBackfillScanner.RawSmsMessage("vm-idfcfb", fastagBody, validTs1DupSameMin),
            // OTP -> blocked locally
            SmsBackfillScanner.RawSmsMessage("AD-HDFCBK", "123456 is your OTP for Rs.500.00 txn. Do not share.", validTs2),
            // Personal 10-digit -> blocked locally
            SmsBackfillScanner.RawSmsMessage("+919876543210", "Paid Rs.500 for lunch today.", validTs2),
            // Valid business SMS #2 -> kept
            SmsBackfillScanner.RawSmsMessage("AD-HDFCBK", royalChinaBody, validTs2),
        )

        val kept = SmsBackfillScanner.filterBackfillMessages(messages, cutoff)
        assertEquals(2, kept.size)
        assertEquals("2026-12-24 09:03:12", kept[0].second)
        assertEquals("2026-12-27 21:08:05", kept[1].second)
        assertTrue(kept.all { (msg, _) -> SmsPrivacyFilter.isBusinessExpenseSms(msg.sender, msg.body) })
    }
}
