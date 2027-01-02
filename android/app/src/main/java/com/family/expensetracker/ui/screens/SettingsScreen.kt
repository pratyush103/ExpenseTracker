package com.family.expensetracker.ui.screens

import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.family.expensetracker.BuildConfig
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.OtaVersionDto
import com.family.expensetracker.data.worker.MetadataSyncWorker
import com.family.expensetracker.ota.OtaUpdater
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    prefs: SecurePrefs,
    queuedOfflineCount: Int,
    syncStatus: String,
    onSyncNow: () -> Unit,
    onOpenPastSms: () -> Unit,
    onThemeChanged: (dynamicEnabled: Boolean, darkOverride: String) -> Unit,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var apiUrl by remember { mutableStateOf(prefs.apiBaseUrl) }
    var bearerToken by remember { mutableStateOf(prefs.bearerToken) }
    var sheetUrl by remember { mutableStateOf(prefs.sheetUrl) }
    var activeMember by remember { mutableStateOf(prefs.activeMemberId) }
    var dynamicColor by remember { mutableStateOf(prefs.dynamicColorEnabled) }
    var darkOverride by remember { mutableStateOf(prefs.darkModeOverride) }
    var nlsEnabled by remember { mutableStateOf(prefs.notificationListenerEnabled) }
    var otaStatus by remember { mutableStateOf("v${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})") }
    var availableUpdate by remember { mutableStateOf<OtaVersionDto?>(null) }
    var isCheckingOta by remember { mutableStateOf(false) }
    var isDownloadingOta by remember { mutableStateOf(false) }
    var isFetchingSheetUrl by remember { mutableStateOf(false) }
    var isEditingCredentials by remember { mutableStateOf(!prefs.isConfigured()) }
    var savedMessage by remember { mutableStateOf("") }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Settings & Device Setup") },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = "Back",
                        )
                    }
                },
            )
        },
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {

        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Backend Connection", style = MaterialTheme.typography.titleMedium)
                val looksLikeDriveFolder = sheetUrl.contains("drive.google.com/drive/folders", ignoreCase = true)

                if (isEditingCredentials) {
                    OutlinedTextField(
                        value = apiUrl,
                        onValueChange = { apiUrl = it },
                        label = { Text("Cloud Run API URL") },
                        placeholder = { Text("https://expense-api-xxx.a.run.app") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = bearerToken,
                        onValueChange = { bearerToken = it },
                        label = { Text("Per-Device Bearer Token") },
                        visualTransformation = PasswordVisualTransformation(),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = sheetUrl,
                        onValueChange = { sheetUrl = it },
                        label = { Text("Google Sheet URL (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(
                            Triple("Cloud Run API URL", apiUrl.isNotBlank(), false),
                            Triple("Per-Device Bearer Token", bearerToken.isNotBlank(), false),
                            Triple(
                                "Google Sheet URL",
                                sheetUrl.isNotBlank() && !looksLikeDriveFolder,
                                looksLikeDriveFolder,
                            ),
                        ).forEach { (label, ok, warn) ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = label,
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                                Icon(
                                    imageVector = if (ok) Icons.Default.CheckCircle else Icons.Default.Warning,
                                    contentDescription = if (ok) "Saved" else "Needs attention",
                                    tint = when {
                                        ok -> MaterialTheme.colorScheme.primary
                                        warn -> MaterialTheme.colorScheme.error
                                        else -> MaterialTheme.colorScheme.onSurfaceVariant
                                    },
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        }
                    }
                }

                if (looksLikeDriveFolder) {
                    Text(
                        text = "This looks like a Drive folder link — use your Google Sheet URL (docs.google.com/spreadsheets/...).",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
                if (looksLikeDriveFolder || sheetUrl.isBlank()) {
                    TextButton(
                        enabled = !isFetchingSheetUrl,
                        onClick = {
                            isFetchingSheetUrl = true
                            scope.launch {
                                val res = runCatching {
                                    withContext(Dispatchers.IO) {
                                        val api = ApiClientFactory.create(context)
                                            ?: error("Save API URL & Bearer token first")
                                        api.getConfig()
                                    }
                                }
                                res.onSuccess { cfg ->
                                    if (cfg.sheetUrl.isNotBlank()) {
                                        sheetUrl = cfg.sheetUrl
                                        prefs.sheetUrl = cfg.sheetUrl
                                        savedMessage = "Connected Google Sheet URL filled & saved"
                                    } else {
                                        savedMessage = "Backend did not return a Sheet URL"
                                    }
                                }.onFailure { err ->
                                    savedMessage = "Could not fetch Sheet URL: ${err.message}"
                                }
                                isFetchingSheetUrl = false
                            }
                        },
                    ) {
                        Text(
                            if (isFetchingSheetUrl) "Loading Sheet URL…"
                            else if (looksLikeDriveFolder) "Use Connected Sheet"
                            else "Auto-fill Connected Sheet"
                        )
                    }
                }
                Text("Active Business Member", style = MaterialTheme.typography.labelMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("p1" to "Pratyush", "p2" to "Utkarsh", "p3" to "Dipashri").forEach { (id, label) ->
                        FilterChip(
                            selected = activeMember == id,
                            onClick = {
                                activeMember = id
                                if (!isEditingCredentials) {
                                    prefs.activeMemberId = id
                                }
                            },
                            label = { Text(label) },
                        )
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (isEditingCredentials) {
                        Button(
                            onClick = {
                                prefs.apiBaseUrl = apiUrl
                                prefs.bearerToken = bearerToken
                                prefs.sheetUrl = sheetUrl
                                prefs.activeMemberId = activeMember
                                MetadataSyncWorker.enqueue(context)
                                isEditingCredentials = !prefs.isConfigured()
                                savedMessage = "Saved securely in EncryptedSharedPreferences"
                            },
                            modifier = Modifier.weight(1f),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
                        ) { Text("Save Credentials", maxLines = 1, softWrap = false) }
                    } else {
                        Button(
                            onClick = {
                                isEditingCredentials = true
                                savedMessage = ""
                            },
                            modifier = Modifier.weight(1f),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
                        ) { Text("Edit Credentials", maxLines = 1, softWrap = false) }
                    }
                    OutlinedButton(
                        onClick = {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(sheetUrl)))
                        },
                        enabled = sheetUrl.isNotBlank(),
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
                    ) { Text("Open Sheet", maxLines = 1, softWrap = false) }
                }
                if (savedMessage.isNotBlank()) {
                    Text(savedMessage, style = MaterialTheme.typography.labelMedium)
                }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Material You & Appearance", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "Dynamic Wallpaper Colors (Charts stay locked)",
                        modifier = Modifier.weight(1f).padding(end = 12.dp),
                    )
                    Switch(
                        checked = dynamicColor,
                        onCheckedChange = {
                            dynamicColor = it
                            prefs.dynamicColorEnabled = it
                            onThemeChanged(it, darkOverride)
                        },
                    )
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("system" to "System", "light" to "Light", "dark" to "Dark").forEach { (mode, label) ->
                        FilterChip(
                            selected = darkOverride == mode,
                            onClick = {
                                darkOverride = mode
                                prefs.darkModeOverride = mode
                                onThemeChanged(dynamicColor, mode)
                            },
                            label = { Text(label) },
                        )
                    }
                }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Sub-₹500 Alert Resilience", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "Enable Notification Listener",
                        modifier = Modifier.weight(1f).padding(end = 12.dp),
                    )
                    Switch(
                        checked = nlsEnabled,
                        onCheckedChange = {
                            nlsEnabled = it
                            prefs.notificationListenerEnabled = it
                        },
                    )
                }
                OutlinedButton(
                    onClick = {
                        context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                    },
                    modifier = Modifier.fillMaxWidth(),
                ) { Text("Open Android Notification Access") }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Sync & Historical SMS Backfill", style = MaterialTheme.typography.titleMedium)
                Text(
                    text = "WorkManager: $syncStatus • Queued offline: $queuedOfflineCount",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = onSyncNow,
                        modifier = Modifier.weight(1f),
                    ) { Text("Sync Now") }
                    OutlinedButton(
                        onClick = onOpenPastSms,
                        modifier = Modifier.weight(1f),
                    ) { Text("Fetch Past SMS") }
                }
            }
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Updates", style = MaterialTheme.typography.titleMedium)
                Text(otaStatus, style = MaterialTheme.typography.bodyMedium)
                availableUpdate?.let { update ->
                    Button(
                        onClick = {
                            isDownloadingOta = true
                            otaStatus = "Downloading v${update.versionName}…"
                            scope.launch {
                                val res = OtaUpdater.downloadAndVerify(context, update)
                                isDownloadingOta = false
                                res.onSuccess { apkFile ->
                                    otaStatus = "SHA-256 verified — opening Android installer…"
                                    runCatching { OtaUpdater.installApk(context, apkFile) }
                                        .onFailure { err ->
                                            otaStatus = "Install failed: ${err.message}. Allow 'Install unknown apps' in Settings."
                                        }
                                }.onFailure { err ->
                                    otaStatus = "Download failed: ${err.message}"
                                }
                            }
                        },
                        enabled = !isDownloadingOta && !isCheckingOta,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        if (isDownloadingOta) {
                            CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                            Spacer(Modifier.width(8.dp))
                            Text("Downloading & verifying…")
                        } else {
                            Text("Download & Install v${update.versionName}")
                        }
                    }
                }
                OutlinedButton(
                    onClick = {
                        isCheckingOta = true
                        scope.launch {
                            otaStatus = "Checking for updates…"
                            when (val res = OtaUpdater.checkForUpdate(context)) {
                                is OtaUpdater.CheckResult.UpToDate -> {
                                    availableUpdate = null
                                    otaStatus = "Up to date (v${res.currentVersion})"
                                }
                                is OtaUpdater.CheckResult.UpdateAvailable -> {
                                    availableUpdate = res.info
                                    otaStatus = "Update available: v${res.info.versionName} — ${res.info.releaseNotes}"
                                }
                                is OtaUpdater.CheckResult.Error -> {
                                    availableUpdate = null
                                    otaStatus = "Check failed: ${res.message}"
                                }
                            }
                            isCheckingOta = false
                        }
                    },
                    enabled = !isDownloadingOta && !isCheckingOta,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    if (isCheckingOta) {
                        CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(8.dp))
                        Text("Checking…")
                    } else {
                        Text("Check for Updates")
                    }
                }
            }
        }

        OutlinedButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) {
            Text("Back to Dashboard")
        }
        Spacer(Modifier.height(24.dp))
    }
    }
}
