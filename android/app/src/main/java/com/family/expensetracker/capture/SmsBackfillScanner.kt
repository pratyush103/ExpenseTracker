package com.family.expensetracker.capture

import android.content.Context
import android.provider.Telephony
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.worker.IngestUploadWorker
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/**
 * On-demand historical SMS inbox scanner that applies SmsPrivacyFilter locally
 * before queuing matching business expense SMS into Room + WorkManager.
 */
object SmsBackfillScanner {

    val IST_ZONE: ZoneId = ZoneId.of("Asia/Kolkata")
    private val IST_FORMATTER: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")

    data class RawSmsMessage(
        val sender: String,
        val body: String,
        val timestampMillis: Long,
    )

    data class BackfillResult(
        val scannedTotal: Int,
        val matchedBusiness: Int,
        val newlyQueued: Int,
        val skippedLocalDuplicates: Int,
    )

    fun formatEpochToIst(epochMillis: Long): String {
        return Instant.ofEpochMilli(epochMillis)
            .atZone(IST_ZONE)
            .format(IST_FORMATTER)
    }

    fun startOfDayIstMillis(date: LocalDate): Long {
        return date.atStartOfDay(IST_ZONE).toInstant().toEpochMilli()
    }

    fun currentIndianFyStartDate(today: LocalDate = LocalDate.now(IST_ZONE)): LocalDate {
        return if (today.monthValue >= 4) {
            LocalDate.of(today.year, 4, 1)
        } else {
            LocalDate.of(today.year - 1, 4, 1)
        }
    }

    fun utcPickerMillisToLocalDate(utcMillis: Long): LocalDate {
        return Instant.ofEpochMilli(utcMillis).atZone(ZoneOffset.UTC).toLocalDate()
    }

    fun localDateToUtcPickerMillis(date: LocalDate): Long {
        return date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
    }

    /**
     * Pure filter for unit testing: enforces time horizon, local privacy gate,
     * and in-batch deduplication by (normalizedSender, trimmedBody, minuteBucket).
     */
    fun filterBackfillMessages(
        messages: List<RawSmsMessage>,
        sinceEpochMillis: Long,
    ): List<Pair<RawSmsMessage, String>> {
        val seen = HashSet<String>()
        val results = ArrayList<Pair<RawSmsMessage, String>>()
        for (msg in messages) {
            if (msg.timestampMillis < sinceEpochMillis) continue
            if (!SmsPrivacyFilter.isBusinessExpenseSms(msg.sender, msg.body)) continue
            val istTs = formatEpochToIst(msg.timestampMillis)
            val dedupKey = "${msg.sender.trim().uppercase()}|${msg.body.trim()}|${istTs.take(16)}"
            if (seen.add(dedupKey)) {
                results.add(msg to istTs)
            }
        }
        return results
    }

    suspend fun scanAndEnqueue(context: Context, sinceDate: LocalDate): BackfillResult {
        val sinceMillis = startOfDayIstMillis(sinceDate)
        val rawMessages = ArrayList<RawSmsMessage>()

        val projection = arrayOf(
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
        )
        val selection = "${Telephony.Sms.DATE} >= ?"
        val selectionArgs = arrayOf(sinceMillis.toString())
        val sortOrder = "${Telephony.Sms.DATE} ASC"

        context.contentResolver.query(
            Telephony.Sms.Inbox.CONTENT_URI,
            projection,
            selection,
            selectionArgs,
            sortOrder,
        )?.use { cursor ->
            val addrIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.ADDRESS)
            val bodyIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.BODY)
            val dateIdx = cursor.getColumnIndexOrThrow(Telephony.Sms.DATE)
            while (cursor.moveToNext()) {
                rawMessages.add(
                    RawSmsMessage(
                        sender = cursor.getString(addrIdx).orEmpty(),
                        body = cursor.getString(bodyIdx).orEmpty(),
                        timestampMillis = cursor.getLong(dateIdx),
                    )
                )
            }
        }

        val filtered = filterBackfillMessages(rawMessages, sinceMillis)
        val dao = AppDatabase.get(context).captureDao()
        var newlyQueued = 0
        var skippedLocal = 0

        for ((msg, istTs) in filtered) {
            val sender = msg.sender.trim()
            val body = msg.body.trim()
            val existing = dao.countMatchingSms(sender, body, istTs.take(16))
            if (existing > 0) {
                skippedLocal += 1
            } else {
                dao.insert(
                    PendingCaptureEntity(
                        sourceChannel = "SMS",
                        senderOrOrigin = sender,
                        rawText = body,
                        timestampIst = istTs,
                        isBackfill = true,
                    )
                )
                newlyQueued += 1
            }
        }

        if (newlyQueued > 0) {
            IngestUploadWorker.syncNow(context)
        }

        return BackfillResult(
            scannedTotal = rawMessages.size,
            matchedBusiness = filtered.size,
            newlyQueued = newlyQueued,
            skippedLocalDuplicates = skippedLocal,
        )
    }
}
