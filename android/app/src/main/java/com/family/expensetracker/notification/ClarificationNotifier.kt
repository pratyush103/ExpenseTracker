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
import com.family.expensetracker.R
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.ExpensePatchDto
import com.family.expensetracker.data.remote.RankedAccountDto
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

object ClarificationNotifier {
    const val CHANNEL_ID = "expense_clarifications"
    const val EXTRA_TX_ID = "extra_tx_id"
    const val EXTRA_ACCOUNT_ID = "extra_account_id"
    const val EXTRA_PAYMENT_MODE = "extra_payment_mode"
    const val EXTRA_NOTIFICATION_ID = "extra_notification_id"

    fun ensureChannel(context: Context) {
        val mgr = context.getSystemService(NotificationManager::class.java) ?: return
        val channel = NotificationChannel(
            CHANNEL_ID,
            context.getString(R.string.notification_channel_clarify),
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "Quick payment account attribution for business bills"
        }
        mgr.createNotificationChannel(channel)
    }

    fun show(
        context: Context,
        txId: String,
        reason: String,
        rankedAccounts: List<RankedAccountDto>,
    ) {
        ensureChannel(context)
        val notifId = txId.hashCode()

        val pickerIntent = Intent(context, AccountPickerActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_TX_ID, txId)
            putExtra(EXTRA_NOTIFICATION_ID, notifId)
        }
        val pickerPending = PendingIntent.getActivity(
            context,
            notifId,
            pickerIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val builder = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle("Pick payment account")
            .setContentText(
                if (reason == "MISSING_PAYMENT_ACCOUNT") {
                    "Receipt saved without tender proof. Tap an account below."
                } else {
                    "Expense needs review ($reason)"
                }
            )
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

        // 3rd action: Pick Account… modal
        builder.addAction(0, "Pick Account…", pickerPending)

        runCatching {
            NotificationManagerCompat.from(context).notify(notifId, builder.build())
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
