package com.family.expensetracker.ota

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import com.family.expensetracker.BuildConfig
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.OtaVersionDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest

/**
 * Self-hosted OTA updater: checks Cloud Run GET /api/ota/version (or falls back to
 * the public GitHub OTA manifest), verifies SHA-256 checksum, and hands off to
 * Android PackageInstaller with explicit STATUS_PENDING_USER_ACTION handling.
 */
object OtaUpdater {

    const val GITHUB_OTA_MANIFEST_URL =
        "https://raw.githubusercontent.com/pratyush103/ExpenseTracker/main/ota/version.json"
    const val ACTION_INSTALL_STATUS = "com.family.expensetracker.OTA_INSTALL_STATUS"

    private val json = Json { ignoreUnknownKeys = true }

    sealed interface CheckResult {
        data class UpToDate(val currentVersion: String) : CheckResult
        data class UpdateAvailable(val info: OtaVersionDto) : CheckResult
        data class Error(val message: String) : CheckResult
    }

    fun isUpdateAvailable(currentVersionCode: Int, manifest: OtaVersionDto): Boolean {
        return manifest.versionCode > currentVersionCode
    }

    fun sha256Hex(bytes: ByteArray): String {
        return MessageDigest.getInstance("SHA-256")
            .digest(bytes)
            .joinToString("") { "%02x".format(it) }
    }

    private fun fetchGithubManifest(): OtaVersionDto {
        val client = OkHttpClient()
        val req = Request.Builder()
            .url(GITHUB_OTA_MANIFEST_URL)
            .header("Cache-Control", "no-cache")
            .build()
        return client.newCall(req).execute().use { resp ->
            check(resp.isSuccessful) { "GitHub OTA manifest failed: HTTP ${resp.code}" }
            val body = resp.body?.string() ?: error("Empty OTA manifest")
            json.decodeFromString(OtaVersionDto.serializer(), body)
        }
    }

    suspend fun checkForUpdate(context: Context): CheckResult = withContext(Dispatchers.IO) {
        try {
            val api = ApiClientFactory.create(context)
            val info = if (api != null) {
                runCatching { api.getOtaVersion() }.getOrElse { fetchGithubManifest() }
            } else {
                fetchGithubManifest()
            }
            if (isUpdateAvailable(BuildConfig.VERSION_CODE, info)) {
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
            val client = OkHttpClient.Builder().followRedirects(true).build()
            val req = Request.Builder().url(info.downloadUrl).build()
            val bytes = client.newCall(req).execute().use { resp ->
                check(resp.isSuccessful) { "Download failed: HTTP ${resp.code}" }
                resp.body?.bytes() ?: error("Empty APK response")
            }
            if (info.sha256.isNotBlank()) {
                val digest = sha256Hex(bytes)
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
            val statusIntent = Intent(context, OtaInstallReceiver::class.java).apply {
                action = ACTION_INSTALL_STATUS
            }
            val pi = PendingIntent.getBroadcast(
                context,
                sessionId,
                statusIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(pi.intentSender)
        }
    }
}

class OtaInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            val confirmIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_INTENT)
            }
            if (confirmIntent != null) {
                confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(confirmIntent)
            }
        }
    }
}
