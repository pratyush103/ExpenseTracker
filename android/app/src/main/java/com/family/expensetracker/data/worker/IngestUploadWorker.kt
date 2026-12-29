package com.family.expensetracker.data.worker

import android.content.Context
import android.util.Base64
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.IngestRequestDto
import com.family.expensetracker.notification.ClarificationNotifier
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

        var anyFailed = false
        for (item in queued) {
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
                    )
                )
                dao.markUploaded(item.id)
                item.localFilePath?.let { File(it).delete() }

                if (resp.clarificationNeeded && resp.txIds.isNotEmpty()) {
                    ClarificationNotifier.show(
                        context = applicationContext,
                        txId = resp.txIds.first(),
                        reason = resp.clarificationReason,
                        rankedAccounts = resp.rankedAccounts,
                    )
                }
            } catch (_: Exception) {
                dao.incrementRetry(item.id)
                anyFailed = true
            }
        }
        dao.pruneUploaded()
        return if (anyFailed) Result.retry() else Result.success()
    }

    companion object {
        private const val WORK_NAME = "expense_ingest_upload"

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
    }
}
