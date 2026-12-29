package com.family.expensetracker.capture

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.worker.IngestUploadWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/**
 * Optional toggleable NotificationListenerService capturing sub-INR 500 UPI/bank alerts
 * (mitigation for RBI Jan 1, 2027 sub-₹500 SMS cutoff).
 */
class ExpenseNotificationListener : NotificationListenerService() {

    private val allowedPackages = setOf(
        "com.google.android.apps.nbu.paisa.user", // Google Pay
        "com.phonepe.app",
        "net.one97.paytm",
        "com.snapwork.hdfc",
        "com.csam.icici.bank.imobile",
        "com.sbi.lotusintouch",
        "com.idfcfirstbank.optimus",
    )

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (!SecurePrefs(applicationContext).notificationListenerEnabled) return
        val pkg = sbn.packageName ?: return
        if (pkg !in allowedPackages) return

        val extras = sbn.notification.extras ?: return
        val title = extras.getString(Notification.EXTRA_TITLE).orEmpty()
        val text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
        val combined = "$title $text".trim()

        // Reuse the privacy filter with a synthetic DLT-style tag so OTPs/promos are dropped.
        if (!SmsPrivacyFilter.isBusinessExpenseSms("AD-PUSHBK", combined)) return

        val timestampIst = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
            .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))

        CoroutineScope(Dispatchers.IO).launch {
            AppDatabase.get(applicationContext).captureDao().insert(
                PendingCaptureEntity(
                    sourceChannel = "NOTIFICATION",
                    senderOrOrigin = pkg,
                    rawText = combined,
                    timestampIst = timestampIst,
                )
            )
            IngestUploadWorker.enqueue(applicationContext)
        }
    }
}
