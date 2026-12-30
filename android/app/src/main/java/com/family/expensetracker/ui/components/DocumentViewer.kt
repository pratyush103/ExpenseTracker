package com.family.expensetracker.ui.components

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.MimeTypeMap
import androidx.core.content.FileProvider
import com.family.expensetracker.data.remote.ApiClientFactory
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Opens a persisted receipt/PDF document.
 * - External HTTPS links (e.g. Google Drive webViewLink) open directly in Drive/browser.
 * - Authenticated backend stream paths (`/api/expenses/uploads/{rawEventId}/file`) download
 *   with the device Bearer token into cache/docs/ and open via FileProvider.
 */
suspend fun openPersistedDocument(
    context: Context,
    url: String,
    fallbackName: String = "receipt",
): Result<Unit> = runCatching {
    val clean = url.trim()
    require(clean.isNotBlank()) { "No document link available." }

    if (clean.startsWith("http://", ignoreCase = true) || clean.startsWith("https://", ignoreCase = true)) {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(clean)).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(intent)
        return@runCatching
    }

    val match = Regex("/api/expenses/uploads/([^/]+)/file").find(clean)
        ?: error("Unsupported document URL format")
    val rawEventId = match.groupValues[1]
    val api = ApiClientFactory.create(context) ?: error("API URL or token not configured")

    val (targetFile, mimeType) = withContext(Dispatchers.IO) {
        val resp = api.downloadUploadFile(rawEventId)
        if (!resp.isSuccessful) error("Could not download document (HTTP ${resp.code()})")
        val body = resp.body() ?: error("Empty document response")
        val contentType = resp.headers()["Content-Type"]?.substringBefore(";")?.trim()
            ?.takeIf { it.isNotBlank() } ?: "application/octet-stream"
        val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(contentType)
            ?: if (contentType.contains("pdf", ignoreCase = true)) "pdf" else "jpg"
        val safeBase = fallbackName.replace(Regex("[^A-Za-z0-9._-]+"), "_").trim('_').take(48)
            .ifBlank { rawEventId }
        val fileName = if (safeBase.endsWith(".$ext", ignoreCase = true)) safeBase else "$safeBase.$ext"
        val docsDir = File(context.cacheDir, "docs").apply { mkdirs() }
        val outFile = File(docsDir, fileName)
        body.byteStream().use { input ->
            outFile.outputStream().use { output -> input.copyTo(output) }
        }
        outFile to contentType
    }

    val contentUri = FileProvider.getUriForFile(
        context,
        "${context.packageName}.fileprovider",
        targetFile,
    )
    val viewIntent = Intent(Intent.ACTION_VIEW).apply {
        setDataAndType(contentUri, mimeType)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    context.startActivity(viewIntent)
}
