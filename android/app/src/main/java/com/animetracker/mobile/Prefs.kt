package com.animetracker.mobile

import android.content.Context
import android.content.SharedPreferences

class Prefs(context: Context) {
    private val sp: SharedPreferences = context.getSharedPreferences("tracker_mobile", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(value) = sp.edit().putString("server_url", cleanServerUrl(value)).apply()

    var token: String
        get() = sp.getString("token", "") ?: ""
        set(value) = sp.edit().putString("token", value).apply()

    var deviceId: String
        get() = sp.getString("device_id", "") ?: ""
        set(value) = sp.edit().putString("device_id", value).apply()

    var deviceName: String
        get() = sp.getString("device_name", "") ?: ""
        set(value) = sp.edit().putString("device_name", value).apply()

    var pairedAt: String
        get() = sp.getString("paired_at", "") ?: ""
        set(value) = sp.edit().putString("paired_at", value).apply()

    var lastSyncAt: Long
        get() = sp.getLong("last_sync_at", 0L)
        set(value) = sp.edit().putLong("last_sync_at", value).apply()

    var lastError: String
        get() = sp.getString("last_error", "") ?: ""
        set(value) = sp.edit().putString("last_error", value).apply()

    var lastPairingCode: String
        get() = sp.getString("last_pairing_code", "") ?: ""
        set(value) = sp.edit().putString("last_pairing_code", value).apply()

    var updateLastCheckAt: Long
        get() = sp.getLong("update_last_check_at", 0L)
        set(value) = sp.edit().putLong("update_last_check_at", value).apply()

    var updateIgnoredCode: Long
        get() = sp.getLong("update_ignored_code", 0L)
        set(value) = sp.edit().putLong("update_ignored_code", value).apply()

    var updateRetryAt: Long
        get() = sp.getLong("update_retry_at", 0L)
        set(value) = sp.edit().putLong("update_retry_at", value).apply()

    var updateReadyInfo: String
        get() = sp.getString("update_ready_info", "") ?: ""
        set(value) = sp.edit().putString("update_ready_info", value).apply()

    val isPaired: Boolean
        get() = serverUrl.isNotBlank() && token.isNotBlank()

    fun clearPairing(keepServer: Boolean = true) {
        val server = serverUrl
        sp.edit().apply {
            remove("token")
            remove("device_id")
            remove("device_name")
            remove("paired_at")
            remove("last_error")
            if (!keepServer) remove("server_url") else putString("server_url", server)
        }.apply()
    }

    companion object {
        fun cleanServerUrl(raw: String): String {
            var text = raw.trim()
            if (text.isEmpty()) return ""
            if (!text.startsWith("http://", true) && !text.startsWith("https://", true)) {
                text = "http://$text"
            }
            return text.trimEnd('/')
        }
    }
}
