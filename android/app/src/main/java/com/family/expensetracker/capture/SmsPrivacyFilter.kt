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

    private val futureDebitRegex = Regex(
        "\\b(?:will\\s+be|scheduled\\s+to\\s+be|to\\s+be|likely\\s+to\\s+be)\\s+(?:debited|deducted|charged)\\b",
        RegexOption.IGNORE_CASE,
    )

    private val executedDebitRegex = Regex(
        "\\b(?:debited|deducted|spent|paid|charged|purchase|sent\\s+rs|refund(?:ed)?|reversed|reversal)\\b",
        RegexOption.IGNORE_CASE,
    )

    private val ignoreIfPaidRegex = Regex(
        "\\b(?:pls\\.?|please\\s+)?ignore\\s+if\\s+(?:already\\s+)?paid\\b.*",
        RegexOption.IGNORE_CASE,
    )

    private val futureRefundRegex = Regex(
        "\\b(?:if\\s+(?:your\\s+account\\s+has\\s+been\\s+)?debited.*|will\\s+be\\s+(?:refunded|reversed).*)",
        RegexOption.IGNORE_CASE,
    )

    private val itRefundCreditRegex = Regex(
        "\\bit\\s+refund\\b.*\\bcredited\\b",
        RegexOption.IGNORE_CASE,
    )

    private val nonExpenseFinancialRegex = Regex(
        "\\b(?:upi[\\s-]*mandate|e[\\s-]*mandate|auto[\\s-]*pay\\s+mandate|standing\\s+instruction|" +
            "collect\\s+request|mandate\\s+(?:has\\s+been\\s+|is\\s+|successfully\\s+)?(?:created|registered|modified|" +
            "revoked|cancelled|paused|updated|deleted|request)|login\\s+into.{0,40}to\\s+authorize|" +
            "approve\\s+(?:the\\s+)?(?:mandate|collect|request)|pre[\\s-]*debit\\s+notification|" +
            "upcoming\\s+(?:auto[\\s-]*debit|emi|mandate|si)|" +
            "(?:txn|transaction|payment)\\s+(?:has\\s+)?(?:failed|declined|unsuccessful)|" +
            "(?:was|is|has\\s+been)\\s+(?:unsuccessful|failed|declined)|" +
            "(?:payment|txn|transaction).{0,80}\\b(?:failed|declined|unsuccessful)|" +
            "declined\\s+due\\s+to|insufficient\\s+(?:balance|funds)|could\\s+not\\s+be\\s+processed|" +
            "(?:total|minimum|min\\.?)\\s+(?:amount\\s+)?due|statement\\s+(?:has\\s+been\\s+)?(?:generated|is\\s+ready)|" +
            "bill\\s+is\\s+due|payment\\s+due\\s+date|new\\s+bill\\s+alert|pay\\s+now!?|last\\s+day\\s+to\\s+pay|" +
            "amount\\s+payable\\s+is|\\bis\\s+due\\s+on\\b|\\bdue\\s+by\\b|" +
            "outstanding\\s+of\\s+(?:rs\\.?|inr|₹).{0,60}\\bis\\s+due\\b)\\b",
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

        // Hard drop OTPs, auth codes, promotions, and incoming IT refund credits.
        if (hardDropRegex.containsMatchIn(cleanBody)) return false
        if (itRefundCreditRegex.containsMatchIn(cleanBody)) return false

        // Strip disclaimers so "Ignore if paid" never counts as a debit and
        // "will be refunded" never disguises an unsuccessful bill payment.
        val strippedBody = ignoreIfPaidRegex.replace(futureRefundRegex.replace(cleanBody, ""), "")

        // Hard drop incoming credits/deposits unless it is explicitly a refund or reversal.
        if (incomingCreditRegex.containsMatchIn(strippedBody) && !refundRegex.containsMatchIn(strippedBody)) {
            return false
        }

        // Drop non-expense financial notices (UPI mandates, collect requests, pre-debit reminders,
        // declined/unsuccessful payments, due-date notices) unless an actual past-tense debit occurred.
        val isFailedPayment = Regex(
            "\\b(?:failed|declined|unsuccessful|could\\s+not\\s+be\\s+processed)\\b",
            RegexOption.IGNORE_CASE,
        ).containsMatchIn(cleanBody)
        if (isFailedPayment) return false

        val bodyWithoutFuture = futureDebitRegex.replace(strippedBody, "")
        val hasExecutedDebit = executedDebitRegex.containsMatchIn(bodyWithoutFuture)
        if ((futureDebitRegex.containsMatchIn(strippedBody) || nonExpenseFinancialRegex.containsMatchIn(strippedBody)) &&
            !hasExecutedDebit
        ) {
            return false
        }

        // Must contain an INR amount AND a debit/spend/toll/refund signal.
        return amountRegex.containsMatchIn(strippedBody) && txnKeywordRegex.containsMatchIn(strippedBody)
    }
}
