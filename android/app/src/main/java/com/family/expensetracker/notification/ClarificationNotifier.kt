package com.family.expensetracker.notification

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.family.expensetracker.AccountPickerActivity
import com.family.expensetracker.MainActivity
import com.family.expensetracker.R
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.ExpensePatchDto
import com.family.expensetracker.data.remote.RankedAccountDto
import com.family.expensetracker.data.remote.TxPreviewDto
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.util.Locale

object ClarificationNotifier {
    const val CHANNEL_ID = "expense_clarifications"
    const val SUMMARY_NOTIFICATION_ID = 9001

    const val EXTRA_TX_ID = "extra_tx_id"
    const val EXTRA_MERCHANT = "extra_merchant"
    const val EXTRA_AMOUNT = "extra_amount"
    const val EXTRA_DATETIME = "extra_datetime"
    const val EXTRA_RAW_TEXT = "extra_raw_text"
    const val EXTRA_CATEGORY = "extra_category"
    const val EXTRA_ACCOUNT_ID = "extra_account_id"
    const val EXTRA_PAYMENT_MODE = "extra_payment_mode"
    const val EXTRA_DRIVE_URL = "extra_drive_url"
    const val EXTRA_NOTIFICATION_ID = "extra_notification_id"

    fun ensureChannel(context: Context) {
        val mgr = context.getSystemService(NotificationManager::class.java) ?: return
        val channel = NotificationChannel(
            CHANNEL_ID,
            context.getString(R.string.notification_channel_clarify),
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Quick payment account selection for business expenses"
        }
        mgr.createNotificationChannel(channel)
    }

    /**
     * Post a single clear notification showing the EXACT merchant, amount, date, and SMS/note snippet.
     * Never used for bulk backfill (>2 items) — see showBatchSummary().
     */
    fun show(
        context: Context,
        txId: String,
        reason: String,
        rankedAccounts: List<RankedAccountDto>,
        preview: TxPreviewDto? = null,
    ) {
        ensureChannel(context)
        val notifId = txId.hashCode()

        val amountFormatted = preview?.let {
            String.format(Locale.US, "₹%,.2f", it.amountNet)
        }.orEmpty()
        val merchant = preview?.merchantCanonical?.ifBlank { null } ?: "Business Expense"
        val dateTime = preview?.txDatetimeIst?.take(16).orEmpty()
        val rawSnippet = preview?.rawTextSnippet.orEmpty()

        val title = if (amountFormatted.isNotBlank()) "$amountFormatted • $merchant" else "Pick account • $merchant"
        val summaryLine = when {
            reason == "POSSIBLE_DUP_REVIEW" -> "$dateTime • Possible duplicate — tap to review"
            dateTime.isNotBlank() -> "$dateTime • Choose which bank/card paid this"
            else -> "Choose which bank/card paid this"
        }
        val expandedText = if (rawSnippet.isNotBlank()) "$summaryLine\n$rawSnippet" else summaryLine

        val pickerIntent = Intent(context, AccountPickerActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_TX_ID, txId)
            putExtra(EXTRA_NOTIFICATION_ID, notifId)
            putExtra(EXTRA_MERCHANT, merchant)
            preview?.amountNet?.let { putExtra(EXTRA_AMOUNT, it) }
            putExtra(EXTRA_DATETIME, preview?.txDatetimeIst.orEmpty())
            putExtra(EXTRA_RAW_TEXT, rawSnippet)
            putExtra(EXTRA_CATEGORY, preview?.category.orEmpty())
            putExtra(EXTRA_PAYMENT_MODE, preview?.paymentMode.orEmpty())
        }
        val pickerPending = PendingIntent.getActivity(
            context,
            notifId,
            pickerIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val builder = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(title)
            .setContentText(summaryLine)
            .setStyle(NotificationCompat.BigTextStyle().bigText(expandedText))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(pickerPending)

        // Dynamic top-2 ranked account actions.
        rankedAccounts.take(2).forEachIndexed { idx, acc ->
            val actionIntent = Intent(context, QuickAccountReplyReceiver::class.java).apply {
                putExtra(EXTRA_TX_ID, txId)
                putExtra(EXTRA_ACCOUNT_ID, acc.accountId)
                putExtra(EXTRA_PAYMENT_MODE, acc.paymentMode)
                putExtra(EXTRA_NOTIFICATION_ID, notifId)
            }
            val pi = PendingIntent.getBroadcast(
                context,
                notifId + idx + 1,
                actionIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            builder.addAction(0, acc.displayName.take(18), pi)
        }

        // 3rd action: open modal picker
        builder.addAction(0, "Pick Account…", pickerPending)

        runCatching {
            NotificationManagerCompat.from(context).notify(notifId, builder.build())
        }
    }

    /**
     * Post ONE single summary notification after a historical SMS backfill or batch sync.
     */
    fun showBatchSummary(
        context: Context,
        totalProcessed: Int,
        needsReviewCount: Int,
    ) {
        ensureChannel(context)
        val openAppIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pending = PendingIntent.getActivity(
            context,
            SUMMARY_NOTIFICATION_ID,
            openAppIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val title = "SMS Sync Complete ($totalProcessed processed)"
        val body = if (needsReviewCount > 0) {
            "$needsReviewCount expense(s) need a payment account. Tap to review in Pending."
        } else {
            "All expenses matched automatically — nothing pending."
        }

        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .setContentIntent(pending)
            .build()

        runCatching {
            NotificationManagerCompat.from(context).notify(SUMMARY_NOTIFICATION_ID, notification)
        }
    }
}

class QuickAccountReplyReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val txId = intent.getStringExtra(ClarificationNotifier.EXTRA_TX_ID) ?: return
        val accountId = intent.getStringExtra(ClarificationNotifier.EXTRA_ACCOUNT_ID) ?: return
        val paymentMode = intent.getStringExtra(ClarificationNotifier.EXTRA_PAYMENT_MODE) ?: return
        val notifId = intent.getIntExtra(ClarificationNotifier.EXTRA_NOTIFICATION_ID, 0)

        val pendingResult = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val api = ApiClientFactory.create(context) ?: return@launch
                val current = api.getPending().firstOrNull { it.txId == txId } ?: return@launch
                api.patchExpense(
                    txId = txId,
                    patch = ExpensePatchDto(
                        updatedAtIst = current.updatedAtIst,
                        accountId = accountId,
                        paymentMode = paymentMode,
                        status = "CONFIRMED",
                    ),
                )
                NotificationManagerCompat.from(context).cancel(notifId)
            } catch (_: Exception) {
                // Leave notification active so user can tap Pick Account… to retry.
            } finally {
                pendingResult.finish()
            }
        }
    }
}
