package com.family.expensetracker.ota

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import com.family.expensetracker.BuildConfig
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.OtaVersionDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest

/**
 * Self-hosted OTA updater: checks GET /api/ota/version, verifies SHA-256 checksum,
 * and hands off to Android PackageInstaller.
 */
object OtaUpdater {

    sealed interface CheckResult {
        data object NotConfigured : CheckResult
        data class UpToDate(val currentVersion: String) : CheckResult
        data class UpdateAvailable(val info: OtaVersionDto) : CheckResult
        data class Error(val message: String) : CheckResult
    }

    suspend fun checkForUpdate(context: Context): CheckResult = withContext(Dispatchers.IO) {
        val api = ApiClientFactory.create(context) ?: return@withContext CheckResult.NotConfigured
        try {
            val info = api.getOtaVersion()
            if (info.versionCode > BuildConfig.VERSION_CODE) {
                CheckResult.UpdateAvailable(info)
            } else {
                CheckResult.UpToDate(BuildConfig.VERSION_NAME)
            }
        } catch (e: Exception) {
            CheckResult.Error(e.message ?: "Failed to check OTA manifest")
        }
    }

    suspend fun downloadAndVerify(
        context: Context,
        info: OtaVersionDto,
    ): Result<File> = withContext(Dispatchers.IO) {
        runCatching {
            val client = OkHttpClient()
            val req = Request.Builder().url(info.downloadUrl).build()
            val bytes = client.newCall(req).execute().use { resp ->
                check(resp.isSuccessful) { "Download failed: HTTP ${resp.code}" }
                resp.body?.bytes() ?: error("Empty APK response")
            }
            if (info.sha256.isNotBlank()) {
                val digest = MessageDigest.getInstance("SHA-256")
                    .digest(bytes)
                    .joinToString("") { "%02x".format(it) }
                check(digest.equals(info.sha256.trim(), ignoreCase = true)) {
                    "SHA-256 checksum mismatch! Expected ${info.sha256}, got $digest"
                }
            }
            File(context.cacheDir, "ota-${info.versionCode}.apk").apply {
                writeBytes(bytes)
            }
        }
    }

    fun installApk(context: Context, apkFile: File) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("expense_tracker_ota", 0, apkFile.length()).use { out ->
                apkFile.inputStream().use { input -> input.copyTo(out) }
                session.fsync(out)
            }
            val intent = Intent(Intent.ACTION_MAIN)
            val pi = PendingIntent.getActivity(
                context,
                sessionId,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(pi.intentSender)
        }
    }
}
