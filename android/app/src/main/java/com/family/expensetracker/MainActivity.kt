package com.family.expensetracker

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Assessment
import androidx.compose.material.icons.filled.PendingActions
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.family.expensetracker.data.local.AppDatabase
import com.family.expensetracker.data.local.CachedAccountEntity
import com.family.expensetracker.data.local.CachedCategoryEntity
import com.family.expensetracker.data.local.PendingCaptureEntity
import com.family.expensetracker.data.local.SecurePrefs
import com.family.expensetracker.data.remote.ApiClientFactory
import com.family.expensetracker.data.remote.ExpensePatchDto
import com.family.expensetracker.data.remote.StagedTransactionDto
import com.family.expensetracker.data.remote.SummaryDto
import com.family.expensetracker.data.remote.UploadHistoryItemDto
import com.family.expensetracker.data.worker.IngestUploadWorker
import com.family.expensetracker.notification.ClarificationNotifier
import com.family.expensetracker.ui.components.AddExpenseSheet
import com.family.expensetracker.ui.components.PastSmsBackfillDialog
import com.family.expensetracker.ui.components.QuickCashSheet
import com.family.expensetracker.ui.components.openPersistedDocument
import com.family.expensetracker.ui.screens.ActivityScreen
import com.family.expensetracker.ui.screens.PendingScreen
import com.family.expensetracker.ui.screens.SettingsScreen
import com.family.expensetracker.ui.screens.UploadsScreen
import com.family.expensetracker.ui.theme.ExpenseTrackerTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

class MainActivity : ComponentActivity() {

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { /* Permissions handled gracefully inside receivers */ }

    @OptIn(ExperimentalMaterial3Api::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val perms = buildList {
            add(Manifest.permission.RECEIVE_SMS)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        permissionLauncher.launch(perms.toTypedArray())

        val prefs = SecurePrefs(applicationContext)

        setContent {
            var dynamicColor by remember { mutableStateOf(prefs.dynamicColorEnabled) }
            var darkOverride by remember { mutableStateOf(prefs.darkModeOverride) }
            val systemDark = isSystemInDarkTheme()
            val effectiveDark = when (darkOverride) {
                "light" -> false
                "dark" -> true
                else -> systemDark
            }

            ExpenseTrackerTheme(darkTheme = effectiveDark, dynamicColor = dynamicColor) {
                val context = LocalContext.current
                val scope = rememberCoroutineScope()
                val db = remember { AppDatabase.get(context) }
                val queuedCount by db.captureDao().observeQueuedCount().collectAsState(initial = 0)
                val queuedUploads by db.captureDao().observeQueuedUploads().collectAsState(initial = emptyList())
                val syncStatus by remember(context) {
                    IngestUploadWorker.observeWorkState(context)
                }.collectAsState(initial = "Idle")

                var selectedTab by remember { mutableIntStateOf(0) } // 0=Pending, 1=Activity, 2=Uploads
                var summaryScope by remember { mutableStateOf("fy") } // "fy" | "month" | "custom"
                var customStartDate by remember { mutableStateOf<String?>(null) }
                var customEndDate by remember { mutableStateOf<String?>(null) }
                var selectedCategory by remember { mutableStateOf<String?>(null) }
                var selectedMember by remember { mutableStateOf(prefs.activitySelectedMember) }
                var searchQuery by remember { mutableStateOf("") }
                var sortBy by remember { mutableStateOf("date") } // "date" | "amount" | "alpha"
                var sortDir by remember { mutableStateOf("desc") } // "asc" | "desc"
                var hasMoreRecent by remember { mutableStateOf(false) }
                var isLoadingMore by remember { mutableStateOf(false) }
                var isLoadingSummary by remember { mutableStateOf(false) }
                var isLoadingTransactions by remember { mutableStateOf(false) }
                var isLoadingUploads by remember { mutableStateOf(false) }
                var hasLoadedOnce by remember { mutableStateOf(false) }
                val pageSize = 50
                var showSettings by remember { mutableStateOf(false) }
                var showAddMenu by remember { mutableStateOf(false) }
                var showQuickCash by remember { mutableStateOf(false) }
                var showPastSmsDialog by remember { mutableStateOf(false) }
                val snackbarHostState = remember { SnackbarHostState() }
                var pendingItems by remember { mutableStateOf<List<StagedTransactionDto>>(emptyList()) }
                var recentItems by remember { mutableStateOf<List<StagedTransactionDto>>(emptyList()) }
                var uploads by remember { mutableStateOf<List<UploadHistoryItemDto>>(emptyList()) }
                var accountLabels by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
                var summary by remember { mutableStateOf<SummaryDto?>(null) }
                var refreshError by remember { mutableStateOf<String?>(null) }
                var uploadsError by remember { mutableStateOf<String?>(null) }

                fun currentIndianFy(): String {
                    val now = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
                    val year = now.year
                    return if (now.monthValue >= 4) {
                        "FY${year}-${(year + 1) % 100}"
                    } else {
                        "FY${year - 1}-${year % 100}"
                    }
                }

                fun currentMonthKey(): String {
                    return ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
                        .format(DateTimeFormatter.ofPattern("yyyy-MM"))
                }

                suspend fun loadUploads(showLoading: Boolean = true) {
                    val api = ApiClientFactory.create(context) ?: return
                    if (showLoading) isLoadingUploads = true
                    try {
                        val list = withContext(Dispatchers.IO) { api.getUploads(limit = 100) }
                        uploads = list
                        uploadsError = null
                    } catch (err: Exception) {
                        uploadsError = err.message ?: "Could not load upload history"
                    } finally {
                        isLoadingUploads = false
                    }
                }

                suspend fun loadRecentPage(reset: Boolean, showLoading: Boolean = true) {
                    val api = ApiClientFactory.create(context) ?: return
                    if (!reset && (isLoadingMore || !hasMoreRecent)) return
                    if (reset) {
                        if (showLoading) isLoadingTransactions = true
                    } else {
                        isLoadingMore = true
                    }
                    try {
                        val fyArg = if (summaryScope == "fy") currentIndianFy() else null
                        val monthArg = if (summaryScope == "month") currentMonthKey() else null
                        val startArg = if (summaryScope == "custom") customStartDate else null
                        val endArg = if (summaryScope == "custom") customEndDate else null
                        val qArg = searchQuery.trim().ifBlank { null }
                        val offset = if (reset) 0 else recentItems.size
                        val page = withContext(Dispatchers.IO) {
                            api.getRecent(
                                limit = pageSize,
                                offset = offset,
                                fy = fyArg,
                                month = monthArg,
                                startDate = startArg,
                                endDate = endArg,
                                category = selectedCategory,
                                payer = selectedMember,
                                q = qArg,
                                sortBy = sortBy,
                                sortDir = sortDir,
                            )
                        }
                        recentItems = if (reset) {
                            page
                        } else {
                            (recentItems + page).distinctBy { it.txId }
                        }
                        hasMoreRecent = page.size >= pageSize
                        refreshError = null
                    } catch (err: Exception) {
                        refreshError = err.message ?: "Network / rate limit"
                    } finally {
                        if (showLoading) isLoadingTransactions = false
                        isLoadingMore = false
                    }
                }

                suspend fun refreshScope(showLoading: Boolean = true) {
                    val api = ApiClientFactory.create(context) ?: return
                    if (showLoading) {
                        isLoadingSummary = true
                        isLoadingTransactions = true
                    }
                    try {
                        val fyArg = if (summaryScope == "fy") currentIndianFy() else null
                        val monthArg = if (summaryScope == "month") currentMonthKey() else null
                        val startArg = if (summaryScope == "custom") customStartDate else null
                        val endArg = if (summaryScope == "custom") customEndDate else null
                        val qArg = searchQuery.trim().ifBlank { null }
                        val (s, page) = withContext(Dispatchers.IO) {
                            coroutineScope {
                                val sumDeferred = async {
                                    api.getSummary(
                                        month = monthArg,
                                        fy = fyArg,
                                        startDate = startArg,
                                        endDate = endArg,
                                        payer = selectedMember,
                                    )
                                }
                                val recDeferred = async {
                                    api.getRecent(
                                        limit = pageSize,
                                        offset = 0,
                                        fy = fyArg,
                                        month = monthArg,
                                        startDate = startArg,
                                        endDate = endArg,
                                        category = selectedCategory,
                                        payer = selectedMember,
                                        q = qArg,
                                        sortBy = sortBy,
                                        sortDir = sortDir,
                                    )
                                }
                                Pair(sumDeferred.await(), recDeferred.await())
                            }
                        }
                        summary = s
                        recentItems = page
                        hasMoreRecent = page.size >= pageSize
                        refreshError = null
                    } catch (err: Exception) {
                        refreshError = err.message ?: "Network / rate limit"
                    } finally {
                        if (showLoading) {
                            isLoadingSummary = false
                            isLoadingTransactions = false
                        }
                    }
                }

                suspend fun refresh(showLoading: Boolean = true) {
                    val api = ApiClientFactory.create(context) ?: return
                    if (showLoading) {
                        isLoadingSummary = true
                        isLoadingTransactions = true
                    }
                    try {
                        val (p, s, page) = withContext(Dispatchers.IO) {
                            coroutineScope {
                                val accDeferred = async {
                                    runCatching {
                                        val accResp = api.getAccounts(null)
                                        if (accResp.isSuccessful) {
                                            accResp.headers()["ETag"]?.let { prefs.accountsEtag = it }
                                            accResp.body()?.let { list ->
                                                if (list.isNotEmpty()) {
                                                    db.metadataDao().replaceAccounts(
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
                                    }
                                    db.metadataDao().getAccounts().associate {
                                        it.accountId to cleanAccountDisplayName(it.displayName, it.paymentMode)
                                    }
                                }
                                val catDeferred = async {
                                    runCatching {
                                        val catResp = api.getCategories(null)
                                        if (catResp.isSuccessful) {
                                            catResp.headers()["ETag"]?.let { prefs.categoriesEtag = it }
                                            catResp.body()?.let { list ->
                                                if (list.isNotEmpty()) {
                                                    db.metadataDao().replaceCategories(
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
                                    }
                                }
                                val cfgDeferred = async {
                                    if (prefs.sheetUrl.isBlank()) {
                                        runCatching {
                                            val cfg = api.getConfig()
                                            if (cfg.sheetUrl.isNotBlank()) {
                                                prefs.sheetUrl = cfg.sheetUrl
                                            }
                                        }
                                    }
                                }
                                val fyArg = if (summaryScope == "fy") currentIndianFy() else null
                                val monthArg = if (summaryScope == "month") currentMonthKey() else null
                                val startArg = if (summaryScope == "custom") customStartDate else null
                                val endArg = if (summaryScope == "custom") customEndDate else null
                                val qArg = searchQuery.trim().ifBlank { null }
                                val pendingDeferred = async { api.getPending() }
                                val sumDeferred = async {
                                    api.getSummary(
                                        month = monthArg,
                                        fy = fyArg,
                                        startDate = startArg,
                                        endDate = endArg,
                                        payer = selectedMember,
                                    )
                                }
                                val recDeferred = async {
                                    api.getRecent(
                                        limit = pageSize,
                                        offset = 0,
                                        fy = fyArg,
                                        month = monthArg,
                                        startDate = startArg,
                                        endDate = endArg,
                                        category = selectedCategory,
                                        payer = selectedMember,
                                        q = qArg,
                                        sortBy = sortBy,
                                        sortDir = sortDir,
                                    )
                                }
                                catDeferred.await()
                                cfgDeferred.await()
                                accountLabels = accDeferred.await()
                                Triple(pendingDeferred.await(), sumDeferred.await(), recDeferred.await())
                            }
                        }
                        pendingItems = p
                        summary = s
                        recentItems = page
                        hasMoreRecent = page.size >= pageSize
                        hasLoadedOnce = true
                        refreshError = null
                    } catch (err: Exception) {
                        refreshError = err.message ?: "Network / rate limit"
                    } finally {
                        if (showLoading) {
                            isLoadingSummary = false
                            isLoadingTransactions = false
                        }
                    }
                }

                val editTxLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.StartActivityForResult()
                ) { result ->
                    if (result.resultCode != RESULT_OK) return@rememberLauncherForActivityResult
                    val action = result.data?.getStringExtra(AccountPickerActivity.RESULT_ACTION)
                    if (action == "ignore") {
                        val txId = result.data?.getStringExtra(AccountPickerActivity.RESULT_TX_ID).orEmpty()
                        val include = result.data?.getBooleanExtra(AccountPickerActivity.RESULT_INCLUDE_IN_SPEND, true) ?: true
                        val applyAll = result.data?.getBooleanExtra(AccountPickerActivity.RESULT_APPLY_ALL, false) ?: false
                        val merchant = result.data?.getStringExtra(AccountPickerActivity.RESULT_MERCHANT).orEmpty().trim().lowercase()
                        recentItems = recentItems.map { item ->
                            val matchesId = txId.isNotBlank() && item.txId == txId
                            val matchesMerchant = applyAll && merchant.isNotBlank() &&
                                item.merchantCanonical.trim().lowercase() == merchant
                            if (matchesId || matchesMerchant) item.copy(includeInSpend = include) else item
                        }
                    }
                    scope.launch {
                        refresh(showLoading = false)
                        if (selectedTab == 2) loadUploads(showLoading = false)
                    }
                }

                fun openTxReview(item: StagedTransactionDto) {
                    editTxLauncher.launch(
                        Intent(context, AccountPickerActivity::class.java).apply {
                            putExtra(ClarificationNotifier.EXTRA_TX_ID, item.txId)
                            putExtra(ClarificationNotifier.EXTRA_MERCHANT, item.merchantCanonical)
                            putExtra(ClarificationNotifier.EXTRA_AMOUNT, item.amountNet)
                            putExtra(ClarificationNotifier.EXTRA_DATETIME, item.txDatetimeIst)
                            putExtra(ClarificationNotifier.EXTRA_RAW_TEXT, item.notes)
                            putExtra(ClarificationNotifier.EXTRA_CATEGORY, item.category)
                            putExtra(ClarificationNotifier.EXTRA_PAYMENT_MODE, item.paymentMode.orEmpty())
                            putExtra(ClarificationNotifier.EXTRA_DRIVE_URL, item.driveFileUrl)
                        }
                    )
                }

                fun openTxById(txId: String) {
                    val existing = recentItems.firstOrNull { it.txId == txId }
                        ?: pendingItems.firstOrNull { it.txId == txId }
                    if (existing != null) {
                        openTxReview(existing)
                    } else {
                        editTxLauncher.launch(
                            Intent(context, AccountPickerActivity::class.java).apply {
                                putExtra(ClarificationNotifier.EXTRA_TX_ID, txId)
                            }
                        )
                    }
                }

                fun triggerSyncNow() {
                    IngestUploadWorker.syncNow(context)
                    scope.launch {
                        refresh(showLoading = !hasLoadedOnce)
                        if (selectedTab == 2) loadUploads(showLoading = false)
                    }
                }

                LaunchedEffect(showSettings) {
                    if (!showSettings) refresh(showLoading = !hasLoadedOnce)
                }

                LaunchedEffect(selectedTab) {
                    if (!showSettings && selectedTab == 2) {
                        loadUploads(showLoading = uploads.isEmpty())
                    }
                }

                LaunchedEffect(summaryScope, customStartDate, customEndDate, selectedMember) {
                    if (!showSettings && hasLoadedOnce) refreshScope(showLoading = true)
                }

                LaunchedEffect(selectedCategory, sortBy, sortDir) {
                    if (!showSettings && hasLoadedOnce) loadRecentPage(reset = true, showLoading = true)
                }

                LaunchedEffect(searchQuery) {
                    if (!showSettings && hasLoadedOnce) {
                        delay(300L)
                        loadRecentPage(reset = true, showLoading = true)
                    }
                }

                BackHandler(enabled = showSettings) {
                    showSettings = false
                }

                if (showSettings) {
                    SettingsScreen(
                        prefs = prefs,
                        queuedOfflineCount = queuedCount,
                        syncStatus = syncStatus,
                        onSyncNow = ::triggerSyncNow,
                        onOpenPastSms = { showPastSmsDialog = true },
                        onThemeChanged = { dyn, dark ->
                            dynamicColor = dyn
                            darkOverride = dark
                        },
                        onBack = { showSettings = false },
                    )
                } else {
                    Scaffold(
                        snackbarHost = { SnackbarHost(snackbarHostState) },
                        topBar = {
                            TopAppBar(
                                title = {
                                    Text(
                                        when (selectedTab) {
                                            0 -> "Pending Review"
                                            1 -> "Business Activity"
                                            else -> "Upload History"
                                        }
                                    )
                                },
                                actions = {
                                    IconButton(onClick = ::triggerSyncNow) {
                                        if (syncStatus == "Syncing…") {
                                            CircularProgressIndicator(
                                                modifier = Modifier.size(20.dp),
                                                strokeWidth = 2.dp,
                                            )
                                        } else {
                                            Icon(Icons.Default.Sync, contentDescription = "Sync Now")
                                        }
                                    }
                                    IconButton(onClick = { showSettings = true }) {
                                        Icon(Icons.Default.Settings, contentDescription = "Settings")
                                    }
                                },
                            )
                        },
                        floatingActionButton = {
                            FloatingActionButton(onClick = { showAddMenu = true }) {
                                Icon(Icons.Default.Add, contentDescription = "Add Expense")
                            }
                        },
                        bottomBar = {
                            NavigationBar {
                                NavigationBarItem(
                                    selected = selectedTab == 0,
                                    onClick = { selectedTab = 0 },
                                    icon = {
                                        BadgedBox(
                                            badge = {
                                                if (pendingItems.isNotEmpty()) {
                                                    Badge { Text("${pendingItems.size}") }
                                                }
                                            }
                                        ) {
                                            Icon(Icons.Default.PendingActions, contentDescription = "Pending")
                                        }
                                    },
                                    label = { Text("Pending") },
                                )
                                NavigationBarItem(
                                    selected = selectedTab == 1,
                                    onClick = { selectedTab = 1 },
                                    icon = { Icon(Icons.Default.Assessment, contentDescription = "Activity") },
                                    label = { Text("Activity") },
                                )
                                NavigationBarItem(
                                    selected = selectedTab == 2,
                                    onClick = { selectedTab = 2 },
                                    icon = { Icon(Icons.Default.UploadFile, contentDescription = "Uploads") },
                                    label = { Text("Uploads") },
                                )
                            }
                        },
                    ) { innerPadding ->
                        Box(modifier = Modifier.padding(innerPadding)) {
                            when (selectedTab) {
                                0 -> PendingScreen(
                                    pendingItems = pendingItems,
                                    queuedOfflineCount = queuedCount,
                                    syncStatus = syncStatus,
                                    refreshError = refreshError,
                                    onSyncNow = ::triggerSyncNow,
                                    onOpenPastSms = { showPastSmsDialog = true },
                                    onPickAccount = ::openTxReview,
                                    onDismissNonExpense = { item ->
                                        scope.launch {
                                            val api = ApiClientFactory.create(context) ?: return@launch
                                            runCatching {
                                                withContext(Dispatchers.IO) {
                                                    api.patchExpense(
                                                        item.txId,
                                                        ExpensePatchDto(
                                                            updatedAtIst = item.updatedAtIst,
                                                            status = "MERGED_AUTO",
                                                            notes = "Dismissed as non-expense",
                                                        ),
                                                    )
                                                }
                                            }
                                            refresh(showLoading = false)
                                        }
                                    },
                                    onKeepBoth = { item ->
                                        scope.launch {
                                            val api = ApiClientFactory.create(context) ?: return@launch
                                            runCatching {
                                                withContext(Dispatchers.IO) {
                                                    api.patchExpense(
                                                        item.txId,
                                                        ExpensePatchDto(
                                                            updatedAtIst = item.updatedAtIst,
                                                            keepBoth = true,
                                                        ),
                                                    )
                                                }
                                            }
                                            refresh(showLoading = false)
                                        }
                                    },
                                    onRefresh = { scope.launch { refresh(showLoading = true) } },
                                )
                                1 -> ActivityScreen(
                                    summary = summary,
                                    recentItems = recentItems,
                                    accountLabels = accountLabels,
                                    summaryScope = summaryScope,
                                    onScopeChange = {
                                        summaryScope = it
                                        selectedCategory = null
                                    },
                                    customStartDate = customStartDate,
                                    customEndDate = customEndDate,
                                    onCustomRangeChange = { startIso, endIso ->
                                        customStartDate = startIso
                                        customEndDate = endIso
                                        summaryScope = "custom"
                                        selectedCategory = null
                                    },
                                    selectedCategory = selectedCategory,
                                    onCategorySelect = { selectedCategory = it },
                                    selectedMember = selectedMember,
                                    onMemberSelect = { next ->
                                        selectedMember = next
                                        prefs.activitySelectedMember = next
                                        selectedCategory = null
                                    },
                                    sortBy = sortBy,
                                    sortDir = sortDir,
                                    onSortChange = { newBy, newDir ->
                                        sortBy = newBy
                                        sortDir = newDir
                                    },
                                    searchQuery = searchQuery,
                                    onSearchQueryChange = { searchQuery = it },
                                    hasMore = hasMoreRecent,
                                    isLoadingMore = isLoadingMore,
                                    isLoadingSummary = isLoadingSummary,
                                    isLoadingTransactions = isLoadingTransactions,
                                    onLoadMore = { scope.launch { loadRecentPage(reset = false) } },
                                    onTransactionClick = ::openTxReview,
                                )
                                else -> UploadsScreen(
                                    uploads = uploads,
                                    queuedUploads = queuedUploads,
                                    isLoading = isLoadingUploads,
                                    refreshError = uploadsError,
                                    onSyncNow = ::triggerSyncNow,
                                    onRefresh = { scope.launch { loadUploads(showLoading = true) } },
                                    onOpenTransaction = ::openTxById,
                                    onOpenUrl = { url ->
                                        scope.launch {
                                            openPersistedDocument(context, url, "receipt")
                                                .onFailure { err ->
                                                    snackbarHostState.showSnackbar(
                                                        "Could not open document: ${err.message}"
                                                    )
                                                }
                                        }
                                    },
                                )
                            }
                        }
                    }

                    if (showAddMenu) {
                        AddExpenseSheet(
                            defaultMemberId = prefs.activeMemberId,
                            onDismiss = { showAddMenu = false },
                            onChooseCash = { showQuickCash = true },
                            onUploaded = { count ->
                                scope.launch {
                                    snackbarHostState.showSnackbar(
                                        "Queued $count file(s) — uploading & parsing now…"
                                    )
                                    refresh(showLoading = false)
                                    if (selectedTab == 2) loadUploads(showLoading = false)
                                }
                            },
                        )
                    }

                    if (showQuickCash) {
                        QuickCashSheet(
                            defaultMemberId = prefs.activeMemberId,
                            onDismiss = { showQuickCash = false },
                            onSubmit = { amount, payer, category, note ->
                                scope.launch {
                                    val ts = ZonedDateTime.now(ZoneId.of("Asia/Kolkata"))
                                        .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))
                                    withContext(Dispatchers.IO) {
                                        db.captureDao().insert(
                                            PendingCaptureEntity(
                                                sourceChannel = "QUICK_CASH",
                                                amountHint = amount,
                                                payerHint = payer,
                                                categoryHint = category,
                                                noteOverride = note,
                                                timestampIst = ts,
                                            )
                                        )
                                    }
                                    IngestUploadWorker.enqueue(context)
                                    refresh()
                                }
                            },
                        )
                    }
                }

                if (showPastSmsDialog) {
                    PastSmsBackfillDialog(
                        onDismiss = { showPastSmsDialog = false },
                        onCompleted = {
                            scope.launch { refresh() }
                        },
                    )
                }
            }
        }
    }
}
