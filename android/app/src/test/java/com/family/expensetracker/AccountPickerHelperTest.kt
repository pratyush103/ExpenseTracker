package com.family.expensetracker

import com.family.expensetracker.data.local.CachedAccountEntity
import org.junit.Assert.assertEquals
import org.junit.Test

class AccountPickerHelperTest {

    @Test
    fun cleanAccountDisplayName_stripsMemberPrefixesAndNormalizesCash() {
        assertEquals("Cash", cleanAccountDisplayName("Pratyush Cash", "CASH"))
        assertEquals("Cash", cleanAccountDisplayName("Utkarsh Cash", "CASH"))
        assertEquals("Cash", cleanAccountDisplayName("Dipashri Cash", "CASH"))
        assertEquals("Cash", cleanAccountDisplayName("Business Petty Cash", "CASH"))
        assertEquals("PNB UPI (0017)", cleanAccountDisplayName("Pratyush PNB UPI (0017)", "UPI"))
        assertEquals("SBI Credit Card (1223)", cleanAccountDisplayName("Utkarsh SBI Credit Card (1223)", "CREDIT_CARD"))
        assertEquals("YES BANK Prepaid", cleanAccountDisplayName("Dipashri YES BANK Prepaid", "WALLET"))
        assertEquals("IDFC FIRST Business FASTag", cleanAccountDisplayName("IDFC FIRST Business FASTag", "FASTAG"))
    }

    @Test
    fun accountsForPayer_showsOnlyMatchingMemberAndSharedNonCash() {
        val sample = listOf(
            CachedAccountEntity("p1_cash", "Pratyush Cash", "p1", "CASH", 10),
            CachedAccountEntity("p2_cash", "Utkarsh Cash", "p2", "CASH", 11),
            CachedAccountEntity("p3_cash", "Dipashri Cash", "p3", "CASH", 12),
            CachedAccountEntity("shared_cash", "Business Petty Cash", "shared", "CASH", 13),
            CachedAccountEntity("fam_idfc_fastag_2cao", "IDFC FIRST Business FASTag", "shared", "FASTAG", 5),
            CachedAccountEntity("p1_pnb_upi_0017", "Pratyush PNB UPI (0017)", "p1", "UPI", 25),
            CachedAccountEntity("p2_icici_cc_5678", "Utkarsh ICICI Card (5678)", "p2", "CREDIT_CARD", 25),
        )

        val p1List = accountsForPayer(sample, "p1").map { it.accountId }
        assertEquals(listOf("p1_cash", "fam_idfc_fastag_2cao", "p1_pnb_upi_0017"), p1List)

        val sharedList = accountsForPayer(sample, "shared").map { it.accountId }
        assertEquals(listOf("shared_cash", "fam_idfc_fastag_2cao"), sharedList)
    }

    @Test
    fun parseReferenceEntries_formatsMergedSmsAndStripsFraudFooter() {
        val merged = "Tier-1 SMS (JD-PNBSMS-S) | A/c X0017 debited INR 20.00 Dt 23-12-26 22:22:33 to PAYTM TRAVEL thru UPI:6208.Bal INR 14864.49 Not u?Fwd this SMS to 9264092640 to block UPI.-PNB | Tier-1 SMS (JK-PNBSMS-S) | A/c X0017 debited INR 20.00 Dt 23-12-26 22:22:58 to PAYTM TRAVEL thru UPI:3221.Bal INR 14844.49 Not u?Fwd this SMS to 9264092640 to block UPI.-PNB"
        val entries = parseReferenceEntries(merged)
        assertEquals(2, entries.size)
        assertEquals("SMS", entries[0].sourceLabel)
        assertEquals("JD-PNBSMS-S", entries[0].sender)
        assertEquals(false, entries[0].body.contains("9264092640"))
        assertEquals(true, entries[0].body.contains("PAYTM TRAVEL"))
        assertEquals("JK-PNBSMS-S", entries[1].sender)
        assertEquals(false, entries[1].body.contains("Fwd this SMS"))

        val plain = parseReferenceEntries("Royal China GST invoice shared via gallery")
        assertEquals(1, plain.size)
        assertEquals("Reference", plain[0].sourceLabel)
        assertEquals("", plain[0].sender)
        assertEquals("Royal China GST invoice shared via gallery", plain[0].body)
    }
}
