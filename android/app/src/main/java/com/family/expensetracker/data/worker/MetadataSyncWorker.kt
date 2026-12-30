package com.family.expensetracker.data.worker

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.CachedAccountEntity
import com.family.expensetracker.data.local.CachedCategoryEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.remote.ApiClientFactory

class MetadataSyncWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val api = ApiClientFactory.create(applicationContext) ?: return Result.success()
        val prefs = SecurePrefs(applicationContext)
        val dao = AppDatabase.get(applicationContext).metadataDao()

        return try {
            val accEtag = if (dao.getAccounts().isEmpty()) null else prefs.accountsEtag.ifBlank { null }
            val accResp = api.getAccounts(accEtag)
            if (accResp.isSuccessful) {
                accResp.headers()["ETag"]?.let { prefs.accountsEtag = it }
                accResp.body()?.let { list ->
                    if (list.isNotEmpty()) {
                        dao.replaceAccounts(
                            list.map {
                                CachedAccountEntity(
                                    accountId = it.accountId,
                                    displayName = it.displayName,
                                    owner = it.owner,
                                    paymentMode = it.paymentMode,
                                    priorityRank = it.priorityRank,
                                )
                            }
                        )
                    }
                }
            }

            val catEtag = if (dao.getCategories().isEmpty()) null else prefs.categoriesEtag.ifBlank { null }
            val catResp = api.getCategories(catEtag)
            if (catResp.isSuccessful) {
                catResp.headers()["ETag"]?.let { prefs.categoriesEtag = it }
                catResp.body()?.let { list ->
                    if (list.isNotEmpty()) {
                        dao.replaceCategories(
                            list.map {
                                CachedCategoryEntity(
                                    categoryId = it.categoryId,
                                    categoryName = it.categoryName,
                                    colorKey = it.colorKey,
                                    lightHex = it.lightHex,
                                    darkHex = it.darkHex,
                                )
                            }
                        )
                    }
                }
            }
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        fun enqueue(context: Context) {
            val req = OneTimeWorkRequestBuilder<MetadataSyncWorker>()
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                "expense_metadata_sync",
                ExistingWorkPolicy.REPLACE,
                req,
            )
        }
    }
}
