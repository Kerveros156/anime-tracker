package com.animetracker.mobile

import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

data class ApiResult(
    val ok: Boolean,
    val status: Int,
    val json: JSONObject?,
    val error: String,
)

class ApiClient {
    fun pair(serverUrl: String, code: String, deviceName: String): ApiResult {
        val body = JSONObject().apply {
            put("code", code)
            put("device_name", deviceName)
        }
        return request(serverUrl, "/api/mobile/v1/pair", "POST", body, null, 6000, 12000)
    }

    fun health(serverUrl: String): ApiResult {
        return request(serverUrl, "/api/mobile/v1/health", "GET", null, null, 3000, 6000)
    }

    fun status(serverUrl: String, token: String): ApiResult {
        return request(serverUrl, "/api/mobile/v1/status", "GET", null, token, 3000, 8000)
    }

    fun library(serverUrl: String, token: String): ApiResult {
        return request(serverUrl, "/api/mobile/v1/library", "GET", null, token, 3500, 12000)
    }

    fun androidUpdate(serverUrl: String, token: String): ApiResult {
        return request(serverUrl, "/api/mobile/v1/android/latest", "GET", null, token, 3500, 8000)
    }

    fun event(serverUrl: String, token: String, kind: String, payload: JSONObject): ApiResult {
        val path = if (kind == "action") "/api/mobile/v1/action" else "/api/mobile/v1/observe"
        return request(serverUrl, path, "POST", payload, token, 3500, 14000)
    }

    private fun request(
        serverUrl: String,
        path: String,
        method: String,
        body: JSONObject?,
        token: String?,
        connectTimeoutMs: Int,
        readTimeoutMs: Int,
    ): ApiResult {
        val base = Prefs.cleanServerUrl(serverUrl)
        if (base.isEmpty()) return ApiResult(false, 0, null, "Enter the desktop server URL first.")
        if (!base.startsWith("http://", true) && !base.startsWith("https://", true)) {
            return ApiResult(false, 0, null, "Server URL must start with http:// or https://.")
        }
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(base + path).openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = connectTimeoutMs
                readTimeout = readTimeoutMs
                instanceFollowRedirects = false
                useCaches = false
                setRequestProperty("Accept", "application/json")
                if (token != null && token.isNotBlank()) {
                    setRequestProperty("Authorization", "Bearer $token")
                }
                if (body != null) {
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                }
            }
            if (body != null) {
                OutputStreamWriter(conn.outputStream, StandardCharsets.UTF_8).use { writer ->
                    writer.write(body.toString())
                }
            }
            val status = conn.responseCode
            val stream = if (status in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
            val raw = stream?.let { input ->
                BufferedReader(InputStreamReader(input, StandardCharsets.UTF_8)).use { it.readText() }
            } ?: ""
            val json = if (raw.isNotBlank()) {
                try { JSONObject(raw) } catch (_: Exception) { null }
            } else null
            if (status in 200..299) {
                ApiResult(true, status, json ?: JSONObject(), "")
            } else {
                ApiResult(false, status, json, friendlyError(json, "Server returned HTTP $status"))
            }
        } catch (e: Exception) {
            val message = when (e) {
                is java.net.SocketTimeoutException -> "The desktop app did not respond in time."
                is java.net.ConnectException -> "Could not connect to the desktop app."
                is java.net.UnknownHostException -> "Could not find the desktop server address."
                else -> e.message ?: "Could not reach the desktop app."
            }
            ApiResult(false, 0, null, message)
        } finally {
            conn?.disconnect()
        }
    }

    companion object {
        fun friendlyError(data: JSONObject?, fallback: String): String {
            if (data == null) return fallback
            val detail = data.opt("detail")
            if (detail is String && detail.isNotBlank()) return detail
            if (detail is JSONObject) {
                val message = detail.optString("message", "")
                if (message.isNotBlank()) return message
                val error = detail.optString("error", "")
                if (error.isNotBlank()) return error
            }
            val error = data.optString("error", "")
            if (error.isNotBlank()) return error
            val message = data.optString("message", "")
            if (message.isNotBlank()) return message
            return fallback
        }
    }
}
