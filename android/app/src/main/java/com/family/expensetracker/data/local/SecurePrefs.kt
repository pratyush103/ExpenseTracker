package com.family.expensetracker.data.local

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/**
 * EncryptedSharedPreferences wrapper storing device Bearer token, API URL, active member (p1/p2/p3),
 * theme toggles, ETag headers, and Google Sheet deep-link.
 */
class SecurePrefs(context: Context) {
    private val prefs: SharedPreferences = runCatching {
        val masterKey = MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            context,
            "expense_tracker_secure_prefs",
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }.getOrElse {
        // Fallback only if keystore is unavailable in restricted contexts/tests.
        context.getSharedPreferences("expense_tracker_fallback_prefs", Context.MODE_PRIVATE)
    }

    var apiBaseUrl: String
        get() = prefs.getString("api_base_url", "") ?: ""
        set(value) = prefs.edit().putString("api_base_url", value.trim().trimEnd('/')).apply()

    var bearerToken: String
        get() = prefs.getString("bearer_token", "") ?: ""
        set(value) = prefs.edit().putString("bearer_token", value.trim()).apply()

    var activeMemberId: String
        get() = prefs.getString("active_member_id", "p1") ?: "p1"
        set(value) = prefs.edit().putString("active_member_id", value).apply()

    var sheetUrl: String
        get() = prefs.getString("sheet_url", "") ?: ""
        set(value) = prefs.edit().putString("sheet_url", value.trim()).apply()

    var dynamicColorEnabled: Boolean
        get() = prefs.getBoolean("dynamic_color_enabled", true)
        set(value) = prefs.edit().putBoolean("dynamic_color_enabled", value).apply()

    var darkModeOverride: String
        get() = prefs.getString("dark_mode_override", "system") ?: "system"
        set(value) = prefs.edit().putString("dark_mode_override", value).apply()

    var notificationListenerEnabled: Boolean
        get() = prefs.getBoolean("notification_listener_enabled", false)
        set(value) = prefs.edit().putBoolean("notification_listener_enabled", value).apply()

    var accountsEtag: String
        get() = prefs.getString("accounts_etag", "") ?: ""
        set(value) = prefs.edit().putString("accounts_etag", value).apply()

    var categoriesEtag: String
        get() = prefs.getString("categories_etag", "") ?: ""
        set(value) = prefs.edit().putString("categories_etag", value).apply()

    var activitySelectedMember: String?
        get() = prefs.getString("activity_selected_member", "")?.trim()?.ifBlank { null }
        set(value) = prefs.edit().putString("activity_selected_member", value?.trim().orEmpty()).apply()

    fun isConfigured(): Boolean = apiBaseUrl.isNotBlank() && bearerToken.isNotBlank()
}
