package com.family.expensetracker

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.CachedAccountEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.ExpensePatchDto
import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.notification.ClarificationNotifier
import com.family.expensetracker.ui.theme.ExpenseTrackerTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Translucent notification clarification modal for assigning payer, payment account,
 * and inline ₹ amount/category edits with imePadding() keyboard safety.
 */
class AccountPickerActivity : ComponentActivity() {

    @OptIn(ExperimentalLayoutApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val txId = intent.getStringExtra(ClarificationNotifier.EXTRA_TX_ID).orEmpty()
        val notifId = intent.getIntExtra(ClarificationNotifier.EXTRA_NOTIFICATION_ID, 0)
        val prefs = SecurePrefs(applicationContext)

        setContent {
            ExpenseTrackerTheme(dynamicColor = prefs.dynamicColorEnabled) {
                val scope = rememberCoroutineScope()
                var tx by remember { mutableStateOf<StagedTransactionDto?>(null) }
                var accounts by remember { mutableStateOf<List<CachedAccountEntity>>(emptyList()) }
                var selectedAccountId by remember { mutableStateOf("") }
                var selectedMode by remember { mutableStateOf("UPI") }
                var payer by remember { mutableStateOf(prefs.activeMemberId) }
                var amountText by remember { mutableStateOf("") }
                var category by remember { mutableStateOf("Dining & Food") }
                var errorText by remember { mutableStateOf("") }

                LaunchedEffect(txId) {
                    withContext(Dispatchers.IO) {
                        val db = AppDatabase.get(applicationContext)
                        accounts = db.metadataDao().getAccounts()
                        val api = ApiClientFactory.create(applicationContext)
                        if (api != null) {
                            runCatching {
                                tx = api.getPending().firstOrNull { it.txId == txId }
                                tx?.let {
                                    amountText = it.amountNet.toString()
                                    payer = it.payer
                                    category = it.category
                                    selectedAccountId = it.accountId.orEmpty()
                                    selectedMode = it.paymentMode ?: "UPI"
                                }
                            }
                        }
                    }
                }

                Box(
                    modifier = Modifier.fillMaxSize().padding(20.dp).imePadding(),
                    contentAlignment = Alignment.BottomCenter,
                ) {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(
                            modifier = Modifier
                                .verticalScroll(rememberScrollState())
                                .padding(20.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Text(
                                text = tx?.merchantCanonical ?: "Assign Payment Account",
                                style = MaterialTheme.typography.headlineSmall,
                            )

                            OutlinedTextField(
                                value = amountText,
                                onValueChange = { amountText = it },
                                label = { Text("Final Amount (₹)") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                                singleLine = true,
                                modifier = Modifier.fillMaxWidth(),
                            )

                            Text("Payer", style = MaterialTheme.typography.labelMedium)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf(
                                    "p1" to "Pratyush",
                                    "p2" to "Utkarsh",
                                    "p3" to "Dipashri",
                                    "shared" to "Shared",
                                ).forEach { (id, label) ->
                                    FilterChip(
                                        selected = payer == id,
                                        onClick = { payer = id },
                                        label = { Text(label) },
                                    )
                                }
                            }

                            Text("Account", style = MaterialTheme.typography.labelMedium)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                val fallback = if (accounts.isEmpty()) {
                                    listOf(
                                        CachedAccountEntity("p1_cash", "Pratyush Cash", "p1", "CASH", 10),
                                        CachedAccountEntity("p2_cash", "Utkarsh Cash", "p2", "CASH", 11),
                                        CachedAccountEntity("p3_cash", "Dipashri Cash", "p3", "CASH", 12),
                                        CachedAccountEntity("shared_cash", "Business Cash", "shared", "CASH", 13),
                                    )
                                } else accounts
                                fallback.forEach { acc ->
                                    FilterChip(
                                        selected = selectedAccountId == acc.accountId,
                                        onClick = {
                                            selectedAccountId = acc.accountId
                                            selectedMode = acc.paymentMode
                                        },
                                        label = { Text(acc.displayName) },
                                    )
                                }
                            }

                            if (errorText.isNotBlank()) {
                                Text(errorText, color = MaterialTheme.colorScheme.error)
                            }

                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(
                                    onClick = { finish() },
                                    modifier = Modifier.weight(1f),
                                ) { Text("Cancel") }

                                Button(
                                    onClick = {
                                        val currentTx = tx
                                        if (currentTx == null || selectedAccountId.isBlank()) {
                                            errorText = "Select an account to confirm."
                                            return@Button
                                        }
                                        scope.launch {
                                            val result = runCatching {
                                                withContext(Dispatchers.IO) {
                                                    val api = ApiClientFactory.create(applicationContext)
                                                        ?: error("API not configured")
                                                    api.patchExpense(
                                                        txId = currentTx.txId,
                                                        patch = ExpensePatchDto(
                                                            updatedAtIst = currentTx.updatedAtIst,
                                                            accountId = selectedAccountId,
                                                            paymentMode = selectedMode,
                                                            payer = payer,
                                                            category = category,
                                                            amountNet = amountText.toDoubleOrNull(),
                                                            status = "CONFIRMED",
                                                        ),
                                                    )
                                                }
                                            }
                                            if (result.isSuccess) {
                                                if (notifId != 0) {
                                                    NotificationManagerCompat.from(applicationContext).cancel(notifId)
                                                }
                                                finish()
                                            } else {
                                                errorText = result.exceptionOrNull()?.message ?: "Update failed"
                                            }
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                ) { Text("Confirm") }
                            }
                        }
                    }
                }
            }
        }
    }
}
