package com.family.expensetracker.capture

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.worker.IngestUploadWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.ZonedDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * Exempt SMS_RECEIVED receiver: runs SmsPrivacyFilter locally before touching DB or network.
 */
class SmsExpenseReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val messages = Telephony.Sms.Intents.getMessagesFromIntent(intent)
        if (messages.isEmpty()) return

        val sender = messages.first().originatingAddress.orEmpty()
        val body = messages.joinToString(separator = "") { it.messageBody.orEmpty() }

        // Local privacy gate — 0 DB writes, 0 network calls for OTPs/promos/personal texts.
        if (!SmsPrivacyFilter.isBusinessExpenseSms(sender, body)) return

        val pendingResult = goAsync()
        val timestampIst = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
            .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))

        CoroutineScope(Dispatchers.IO).launch {
            try {
                val db = AppDatabase.get(context)
                db.captureDao().insert(
                    PendingCaptureEntity(
                        sourceChannel = "SMS",
                        senderOrOrigin = sender,
                        rawText = body,
                        timestampIst = timestampIst,
                    )
                )
                IngestUploadWorker.enqueue(context)
            } finally {
                pendingResult.finish()
            }
        }
    }
}
