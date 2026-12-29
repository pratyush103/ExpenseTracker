package com.family.expensetracker.ui.components

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.family.expensetracker.capture.SmsBackfillScanner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.format.DateTimeFormatter

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun PastSmsBackfillDialog(
    onDismiss: () -> Unit,
    onCompleted: (SmsBackfillScanner.BackfillResult) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val today = remember { LocalDate.now(SmsBackfillScanner.IST_ZONE) }
    val todayUtcMillis = remember { SmsBackfillScanner.localDateToUtcPickerMillis(today) }
    val dateFormatter = remember { DateTimeFormatter.ofPattern("dd MMM yyyy") }

    var selectedPreset by remember { mutableStateOf("30d") }
    var selectedDate by remember { mutableStateOf(today.minusDays(30)) }
    var showDatePicker by remember { mutableStateOf(false) }
    var isScanning by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var lastResult by remember { mutableStateOf<SmsBackfillScanner.BackfillResult?>(null) }

    fun startScan() {
        isScanning = true
        statusMessage = null
        scope.launch {
            val outcome = runCatching {
                withContext(Dispatchers.IO) {
                    SmsBackfillScanner.scanAndEnqueue(context, selectedDate)
                }
            }
            isScanning = false
            outcome.onSuccess { res ->
                lastResult = res
                statusMessage = "Scanned ${res.scannedTotal} SMS • Matched ${res.matchedBusiness} business alerts • Queued ${res.newlyQueued} for sync" +
                    if (res.skippedLocalDuplicates > 0) " (${res.skippedLocalDuplicates} already queued)" else ""
                onCompleted(res)
            }.onFailure { err ->
                statusMessage = "Scan failed: ${err.message ?: "Unable to read SMS inbox"}"
            }
        }
    }

    val readSmsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            startScan()
        } else {
            statusMessage = "READ_SMS permission denied. On Samsung One UI, check Settings → Apps → Expense Tracker → Allow restricted settings and grant SMS permission."
        }
    }

    AlertDialog(
        onDismissRequest = { if (!isScanning) onDismiss() },
        title = { Text("Fetch Past Business SMS") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(
                    text = "Choose how far back to scan your inbox. OTPs, promos, and personal 10-digit numbers are strictly dropped on-device.",
                    style = MaterialTheme.typography.bodyMedium,
                )

                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(
                        "7d" to "7 Days" to today.minusDays(7),
                        "30d" to "30 Days" to today.minusDays(30),
                        "90d" to "90 Days" to today.minusDays(90),
                        "fy" to "This Indian FY (1 Apr)" to SmsBackfillScanner.currentIndianFyStartDate(today),
                    ).forEach { (meta, date) ->
                        val (key, label) = meta
                        FilterChip(
                            selected = selectedPreset == key,
                            onClick = {
                                selectedPreset = key
                                selectedDate = date
                            },
                            label = { Text(label) },
                            enabled = !isScanning,
                        )
                    }
                }

                OutlinedButton(
                    onClick = { showDatePicker = true },
                    enabled = !isScanning,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.Default.CalendarMonth, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("Pick Start Date…")
                }

                Text(
                    text = "From: ${selectedDate.format(dateFormatter)} (IST) → Today",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.primary,
                )

                if (isScanning) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                        Text("Scanning SMS inbox locally…", style = MaterialTheme.typography.bodyMedium)
                    }
                }

                statusMessage?.let { msg ->
                    Text(
                        text = msg,
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (lastResult != null) {
                            MaterialTheme.colorScheme.primary
                        } else {
                            MaterialTheme.colorScheme.error
                        },
                    )
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val hasPermission = ContextCompat.checkSelfPermission(
                        context,
                        Manifest.permission.READ_SMS,
                    ) == PackageManager.PERMISSION_GRANTED
                    if (hasPermission) {
                        startScan()
                    } else {
                        readSmsLauncher.launch(Manifest.permission.READ_SMS)
                    }
                },
                enabled = !isScanning,
            ) {
                Text(if (lastResult == null) "Scan & Queue" else "Scan Again")
            }
        },
        dismissButton = {
            TextButton(
                onClick = onDismiss,
                enabled = !isScanning,
            ) {
                Text(if (lastResult == null) "Cancel" else "Done")
            }
        },
    )

    if (showDatePicker) {
        val pickerState = rememberDatePickerState(
            initialSelectedDateMillis = SmsBackfillScanner.localDateToUtcPickerMillis(selectedDate),
            selectableDates = object : SelectableDates {
                override fun isSelectableDate(utcTimeMillis: Long): Boolean {
                    return utcTimeMillis <= todayUtcMillis
                }
            },
        )
        DatePickerDialog(
            onDismissRequest = { showDatePicker = false },
            confirmButton = {
                TextButton(
                    onClick = {
                        pickerState.selectedDateMillis?.let { millis ->
                            selectedDate = SmsBackfillScanner.utcPickerMillisToLocalDate(millis)
                            selectedPreset = "custom"
                        }
                        showDatePicker = false
                    }
                ) {
                    Text("Select")
                }
            },
            dismissButton = {
                TextButton(onClick = { showDatePicker = false }) {
                    Text("Cancel")
                }
            },
        ) {
            DatePicker(state = pickerState)
        }
    }
}
