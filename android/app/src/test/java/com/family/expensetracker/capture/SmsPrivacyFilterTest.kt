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
            "VD-SBIUPI-S" to "Dear Customer, You have received a UPI-Mandate collect request from JIO PLATFORMS LIMITED for Rs.13428.00. Login into Google Pay application to authorize. -SBI",
            "VD-SBIUPI-S" to "UPI-Mandate successfully created towards Google Play for Rs550.00 -SBI",
            "AD-HDFCBK-S" to "Pre-debit notification: Rs.999.00 will be debited from your A/c XX1234 on 05-01-27 for Netflix auto-pay mandate.",
            "VM-HDFCBK-S" to "New Bill Alert: Your SBI Card Bill 0071 of Rs.190906.75 is due on 02-Sep-2026. To pay, login to HDFC Bank Net/Mobile Banking>BillPay T&C. Ignore if paid",
            "VD-HDFCBK-S" to "Pay Now! SBIC00000NATDN Bill 4944 of Rs.204083.41 is due on 03-May-2026. Use HDFC Bank NetBanking or Mobile App > BillPay T&C. Ignore if paid",
            "VM-ICICIT-S" to "Last day to pay SBI Card bill of Rs 135965.39 for 4944. To pay visit icici.co/ICICIT/k/DUvfEetn4ZV . Ignore if paid-ICICI Bank.",
            "JD-ADANIE-S" to "Dear Customer, for a/c 153355937, amount payable is Rs.3260, due by 2026-07-02. To pay now click https://1im.in/ADANIE/X4dKasg. Pls ignore if already paid",
            "VM-ICICIT-S" to "Dear Customer, your bill payment towards biller SBI Card of amount Rs 190906.75 was unsuccessful. If your account has been debited, it will be refunded in 5 working days.",
            "JD-SBIBNK-S" to "Dear Customer, For PAN XXXXXX414R, An IT Refund amount of Rs 79740 for AY-2026-27 has been credited to your account XXXXXXXXXX6413 on 2026-10-02. -SBI",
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
            "AD-HDFCBK" to "Rs.550.00 debited from A/c XX1234 via UPI-Mandate towards Google Play on 24-10-26.",
            "JD-CBSSBI-S" to "Your A/C XXXXX502261 Debited INR 50.00 on 04/10/26 -Transferred to PPF PENALTYA/C. Avl Balance INR 2,500.00-SBI",
            "VA-SBICRD-S" to "Rs.3,749.00 spent on your SBI Credit Card ending 0071 at DISTRICT on 05/04/26. Trxn. not done by you? Report at https://sbicard.com/Dispute",
            "JM-HDFCBK-S" to "Bill Paid! AdaniMumbai Bill 153355937 of Rs. 3180.00 paid on 12-Nov-2026 from HDFC Bank Account XXXXXXXXXX6413. BillPay Ref: HGAMP079440679584417",
        )

        allowed.forEach { (sender, body) ->
            assertTrue(
                "Valid transaction SMS wrongly dropped [$sender]: $body",
                SmsPrivacyFilter.isBusinessExpenseSms(sender, body),
            )
        }
    }
}
