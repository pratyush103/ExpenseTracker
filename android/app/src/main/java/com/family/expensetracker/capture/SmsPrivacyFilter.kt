package com.family.expensetracker.capture

/**
 * Pure Kotlin local SMS privacy filter (zero Android dependencies for fast JUnit testing).
 *
 * Strictly permits ONLY alphanumeric Indian DLT senders matching transactional debit/spend/toll/refund
 * alerts. Drops OTPs, MPINs, CVVs, promotional spam, and 10-digit personal phone numbers locally.
 */
object SmsPrivacyFilter {

    private val dltSenderRegex = Regex("^[A-Z]{2}-[A-Z0-9]{4,9}(?:-[STPG])?$|^[A-Z]{4,9}$")
    private val phone10DigitRegex = Regex("^(?:\\+?91)?[6-9]\\d{9}$")

    private val hardDropRegex = Regex(
        "\\b(?:otp|one[\\s-]*time\\s*password|verification\\s*code|secret\\s*code|cvv|mpin|pin\\s+is|" +
            "do\\s+not\\s+share|login\\s+code|auth\\s+code|unsubscribe|offer|discount|flat\\s+\\d+%|" +
            "pre[\\s-]*approved|apply\\s+now|win\\s+rs|congratulations|cashback\\s+offer|loan\\s+approved)\\b",
        RegexOption.IGNORE_CASE,
    )

    private val amountRegex = Regex("(?:rs\\.?|inr|₹)\\s*[0-9][0-9,]*(?:\\.[0-9]{1,2})?", RegexOption.IGNORE_CASE)

    private val txnKeywordRegex = Regex(
        "\\b(?:debited|spent|deducted|paid|charged|purchase|txn|transaction|sent\\s+rs|" +
            "refund(?:ed)?|reversed|reversal|fastag|toll|upi|credit\\s+card\\s+payment)\\b",
        RegexOption.IGNORE_CASE,
    )

    private val incomingCreditRegex = Regex(
        "\\b(?:credited|received\\s+(?:rs\\.?|inr|₹)|deposited)\\b",
        RegexOption.IGNORE_CASE,
    )

    private val refundRegex = Regex(
        "\\b(?:refund(?:ed)?|reversed|reversal|credited\\s+back)\\b",
        RegexOption.IGNORE_CASE,
    )

    fun isBusinessExpenseSms(sender: String, body: String): Boolean {
        val cleanSender = sender.trim().uppercase()
        val digitsOnly = cleanSender.replace(Regex("[^0-9+]"), "")

        // Hard drop 10-digit personal phone numbers and blank senders.
        if (cleanSender.isEmpty()) return false
        if (phone10DigitRegex.matches(digitsOnly)) return false
        if (cleanSender.all { it.isDigit() || it == '+' }) return false
        if (!dltSenderRegex.matches(cleanSender)) return false

        val cleanBody = body.trim()
        if (cleanBody.isEmpty()) return false

        // Hard drop OTPs, auth codes, and promotions.
        if (hardDropRegex.containsMatchIn(cleanBody)) return false

        // Hard drop incoming credits/deposits unless it is explicitly a refund or reversal.
        if (incomingCreditRegex.containsMatchIn(cleanBody) && !refundRegex.containsMatchIn(cleanBody)) {
            return false
        }

        // Must contain an INR amount AND a debit/spend/toll/refund signal.
        return amountRegex.containsMatchIn(cleanBody) && txnKeywordRegex.containsMatchIn(cleanBody)
    }
}
