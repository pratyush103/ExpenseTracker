package com.family.expensetracker.data.worker

import android.content.Context
import android.util.Base64
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.BatchIngestRequestDto
import com.family.expensetracker.data.remote.IngestRequestDto
import com.family.expensetracker.notification.ClarificationNotifier
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import retrofit2.HttpException
import java.io.File
import java.util.concurrent.TimeUnit

class IngestUploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val api = ApiClientFactory.create(applicationContext) ?: return Result.success()
        val dao = AppDatabase.get(applicationContext).captureDao()
        val queued = dao.getQueued()
        if (queued.isEmpty()) return Result.success()

        val isBatchOrBackfill = queued.size > 2 || queued.any { it.isBackfill }
        var totalProcessed = 0
        var totalNeedsReview = 0
        var anyFailed = false

        val (mediaItems, textItems) = queued.partition { it.localFilePath != null }

        // 1. Upload text/SMS captures in chunks of 25 via /api/ingest/batch (stays well under 60 Sheets writes/min).
        val chunks = textItems.chunked(25)
        chunks.forEachIndexed { idx, chunk ->
            try {
                val payload = BatchIngestRequestDto(
                    items = chunk.map { item ->
                        IngestRequestDto(
                            sourceChannel = item.sourceChannel,
                            rawText = item.rawText,
                            senderOrOrigin = item.senderOrOrigin,
                            timestampIst = item.timestampIst,
                            accountHint = item.accountHint,
                            payerHint = item.payerHint,
                            categoryHint = item.categoryHint,
                            amountHint = item.amountHint,
                            noteOverride = item.noteOverride,
                        )
                    }
                )
                val resp = api.ingestBatch(payload)
                dao.markUploadedBatch(chunk.map { it.id })
                totalProcessed += resp.processed
                totalNeedsReview += resp.clarificationNeededCount

                if (!isBatchOrBackfill && resp.clarificationNeededCount > 0) {
                    resp.previews.forEach { preview ->
                        ClarificationNotifier.show(
                            context = applicationContext,
                            txId = preview.txId,
                            reason = "MISSING_PAYMENT_ACCOUNT",
                            rankedAccounts = emptyList(),
                            preview = preview,
                        )
                    }
                }
            } catch (e: HttpException) {
                if (e.code() == 401) {
                    return Result.failure()
                }
                chunk.forEach { dao.incrementRetry(it.id) }
                anyFailed = true
            } catch (_: Exception) {
                chunk.forEach { dao.incrementRetry(it.id) }
                anyFailed = true
            }
            if (idx < chunks.lastIndex) {
                delay(1500L)
            }
        }

        // 2. Upload media captures individually via /api/ingest.
        for (item in mediaItems) {
            try {
                val fileB64 = item.localFilePath?.let { path ->
                    val f = File(path)
                    if (f.exists()) Base64.encodeToString(f.readBytes(), Base64.NO_WRAP) else null
                }
                val resp = api.ingest(
                    IngestRequestDto(
                        sourceChannel = item.sourceChannel,
                        rawText = item.rawText,
                        senderOrOrigin = item.senderOrOrigin,
                        timestampIst = item.timestampIst,
                        accountHint = item.accountHint,
                        payerHint = item.payerHint,
                        categoryHint = item.categoryHint,
                        amountHint = item.amountHint,
                        noteOverride = item.noteOverride,
                        fileName = item.fileName,
                        mimeType = item.mimeType,
                        fileBase64 = fileB64,
                        deduplicateUpfront = item.deduplicateUpfront,
                    )
                )
                dao.markUploaded(item.id)
                item.localFilePath?.let { File(it).delete() }
                totalProcessed += resp.txIds.size

                if (resp.clarificationNeeded && resp.txIds.isNotEmpty()) {
                    totalNeedsReview += 1
                    if (!isBatchOrBackfill) {
                        ClarificationNotifier.show(
                            context = applicationContext,
                            txId = resp.txIds.first(),
                            reason = resp.clarificationReason,
                            rankedAccounts = resp.rankedAccounts,
                            preview = resp.previews.firstOrNull(),
                        )
                    }
                }
            } catch (e: HttpException) {
                if (e.code() == 401) {
                    return Result.failure()
                }
                dao.incrementRetry(item.id)
                anyFailed = true
            } catch (_: Exception) {
                dao.incrementRetry(item.id)
                anyFailed = true
            }
        }

        dao.pruneUploaded()

        // Single calm summary notification for batch/backfill runs (never per-SMS spam!).
        if (isBatchOrBackfill && (totalProcessed > 0 || totalNeedsReview > 0)) {
            ClarificationNotifier.showBatchSummary(
                context = applicationContext,
                totalProcessed = totalProcessed,
                needsReviewCount = totalNeedsReview,
            )
        }

        return if (anyFailed) Result.retry() else Result.success()
    }

    companion object {
        internal const val WORK_NAME = "expense_ingest_upload"

        fun enqueue(context: Context) {
            val req = OneTimeWorkRequestBuilder<IngestUploadWorker>()
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                WORK_NAME,
                ExistingWorkPolicy.APPEND_OR_REPLACE,
                req,
            )
        }

        fun syncNow(context: Context) {
            val req = OneTimeWorkRequestBuilder<IngestUploadWorker>()
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                WORK_NAME,
                ExistingWorkPolicy.REPLACE,
                req,
            )
            MetadataSyncWorker.enqueue(context)
        }

        fun observeWorkState(context: Context): Flow<String> {
            return WorkManager.getInstance(context)
                .getWorkInfosForUniqueWorkFlow(WORK_NAME)
                .map { infos ->
                    val latest = infos.firstOrNull() ?: return@map "Idle"
                    when (latest.state) {
                        WorkInfo.State.RUNNING -> "Syncing…"
                        WorkInfo.State.ENQUEUED -> if (latest.runAttemptCount > 0) {
                            "Retry scheduled"
                        } else {
                            "Waiting for network"
                        }
                        WorkInfo.State.BLOCKED -> "Waiting for network"
                        WorkInfo.State.SUCCEEDED -> "Synced"
                        WorkInfo.State.FAILED -> "Retry scheduled"
                        WorkInfo.State.CANCELLED -> "Idle"
                    }
                }
        }
    }
}
