package com.family.expensetracker.capture

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Mandatory Privacy Filter Gate:
 * 20-message corpus of Indian OTPs, promotional spam, and 10-digit personal numbers MUST produce 0 captures.
 */
class SmsPrivacyFilterTest {

    @Test
    fun dropsAll20OtpsPromosAndPersonalTexts() {
        val blocked = listOf(
            "VM-HDFCBK" to "123456 is your OTP for Rs.500.00 txn. Do not share with anyone.",
            "AD-ICICIB" to "Your One Time Password is 987654 for login.",
            "VK-SBIUPI" to "Use verification code 441122 to complete UPI registration.",
            "JD-AXISBK" to "Secret code 778899. Never share your MPIN or CVV.",
            "BZ-AMZIND" to "Mega Offer! Flat 50% discount on electronics. Shop now!",
            "AD-SWIGGY" to "Use code SAVE100 for Rs.100 off your next order! Unsubscribe.",
            "VM-HDFCLO" to "Congratulations! Pre-approved loan of Rs.500000. Apply now.",
            "JX-KOTAKB" to "Win Rs.10000 cashback offer on your card today!",
            "+919876543210" to "Paid Rs.500 for lunch, send me half later.",
            "9820123456" to "Debited Rs.240.00 at toll plaza from my account.",
            "919123456789" to "Rs.1200 spent on groceries today.",
            "7001122334" to "Hey, call me back after the meeting.",
            "+918888777766" to "UPI payment of Rs.350 done.",
            "6543210987" to "Sent Rs.2000 for electricity bill.",
            "VM-AIRTEL" to "Your OTP for Airtel Thanks login is 556677.",
            "AD-PAYTMB" to "Your login code is 314159. Do not share.",
            "VK-HDFCBK" to "Card CVV reset auth code is 998811.",
            "AD-INDIGO" to "Special offer: book flights starting Rs.1999!",
            "AX-BAJAJF" to "Your loan approved for Rs.2,00,000. Apply now!",
            "9900112233" to "Did you get the invoice for Rs.1987.00?",
            "VA-PNBSMS-S" to "A/c X0017 credited for INR 700.00 on 18-05-26 20:58:26 by UTKARSH thru UPI.AvlBal INR 907.58.-PNB",
        )

        assertTrue("Corpus must contain at least 20 messages", blocked.size >= 20)
        blocked.forEach { (sender, body) ->
            assertFalse(
                "Privacy leak! Should have dropped [$sender]: $body",
                SmsPrivacyFilter.isBusinessExpenseSms(sender, body),
            )
        }
    }

    @Test
    fun acceptsValidIndianBankUpiAndFastagDebitSms() {
        val allowed = listOf(
            "VM-IDFCFB" to "Alert: Rs.240.00 deducted at Khalapur Toll Plaza for FASTag tag 2CA0. Avl Bal Rs.166.50.",
            "AD-HDFCBK" to "Rs.1806.00 debited via UPI from A/c XX1234 at ROYAL CHINA on 27-12-2026.",
            "VK-ICICIB" to "Thank you for your Credit Card payment of Rs.15000.00 towards card XX5678.",
            "JX-SBIUPI" to "Refund of INR 200.00 reversed to A/c XX9012 on 26-12-2026.",
            "BZ-AXISBK" to "Rs 450.50 spent on your Debit Card ending 4421 at Fuel Station.",
        )

        allowed.forEach { (sender, body) ->
            assertTrue(
                "Valid transaction SMS wrongly dropped [$sender]: $body",
                SmsPrivacyFilter.isBusinessExpenseSms(sender, body),
            )
        }
    }
}
