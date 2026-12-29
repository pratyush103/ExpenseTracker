package com.family.expensetracker.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

private val MEMBER_OPTIONS = listOf(
    "p1" to "Pratyush",
    "p2" to "Utkarsh",
    "p3" to "Dipashri",
    "shared" to "Shared",
)

private val QUICK_CATEGORIES = listOf(
    "Transport / Cab / Toll / Metro",
    "Dining & Food",
    "Groceries & Essentials",
    "Utilities & Bills",
    "Shopping & Lifestyle",
    "Health & Pharmacy",
    "Travel & Lodging",
    "Misc / Uncategorized",
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun QuickCashSheet(
    defaultMemberId: String,
    onDismiss: () -> Unit,
    onSubmit: (amount: Double, payer: String, category: String, note: String) -> Unit,
) {
    var amountText by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    var payer by remember { mutableStateOf(defaultMemberId) }
    var category by remember { mutableStateOf(QUICK_CATEGORIES.first()) }

    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp)
                .imePadding(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Quick Business Cash Entry", style = MaterialTheme.typography.headlineSmall)

            OutlinedTextField(
                value = amountText,
                onValueChange = { amountText = it },
                label = { Text("Amount (₹)") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )

            OutlinedTextField(
                value = note,
                onValueChange = { note = it },
                label = { Text("Merchant / Note") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )

            Text("Payer", style = MaterialTheme.typography.labelMedium)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MEMBER_OPTIONS.forEach { (id, label) ->
                    FilterChip(
                        selected = payer == id,
                        onClick = { payer = id },
                        label = { Text(label) },
                    )
                }
            }

            Text("Category", style = MaterialTheme.typography.labelMedium)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                QUICK_CATEGORIES.take(5).forEach { cat ->
                    FilterChip(
                        selected = category == cat,
                        onClick = { category = cat },
                        label = { Text(cat.substringBefore(" /")) },
                    )
                }
            }

            Button(
                onClick = {
                    val amount = amountText.toDoubleOrNull()
                    if (amount != null && amount > 0.0) {
                        onSubmit(amount, payer, category, note.ifBlank { "Cash Expense" })
                        onDismiss()
                    }
                },
                enabled = (amountText.toDoubleOrNull() ?: 0.0) > 0.0,
                modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
            ) {
                Text("Save Cash Expense")
            }
        }
    }
}
