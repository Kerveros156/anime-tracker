package com.animetracker.mobile

import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors

data class UpdateInfo(
    val versionCode: Long,
    val versionName: String,
    val size: Long,
    val sha256: String,
    val apkUrl: String,
)

sealed class UpdateState {
    object Idle : UpdateState()
    object Checking : UpdateState()
    object UpToDate : UpdateState()
    data class NeedsPermission(val info: UpdateInfo) : UpdateState()
    data class Downloading(val info: UpdateInfo, val bytes: Long, val total: Long) : UpdateState()
    data class Ready(val info: UpdateInfo) : UpdateState()
    data class Installing(val info: UpdateInfo) : UpdateState()
    data class Failed(val message: String) : UpdateState()
}

/**
 * Checks the paired desktop app for a newer Android build, downloads it,
 * verifies its SHA-256 and hands it to Android's package installer.
 *
 * The desktop serves the APK from its own build output, so no external
 * hosting or cloud relay is needed. Android still shows its standard
 * "update this app?" confirmation (and asks once for install permission).
 */
class Updater(private val app: TrackerApp) {
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val listeners = CopyOnWriteArraySet<(UpdateState) -> Unit>()

    private val updateDir: File get() = File(app.filesDir, "updates")
    private val apkFile: File get() = File(updateDir, "update.apk")
    private val partFile: File get() = File(updateDir, "update.apk.part")

    @Volatile
    var state: UpdateState = UpdateState.Idle
        private set

    @Volatile
    private var pendingInfo: UpdateInfo? = null

    @Volatile
    private var busy = false

    fun addListener(listener: (UpdateState) -> Unit) {
        listeners.add(listener)
    }

    fun removeListener(listener: (UpdateState) -> Unit) {
        listeners.remove(listener)
    }

    private fun setState(next: UpdateState) {
        state = next
        main.post { listeners.forEach { it(next) } }
    }

    fun currentVersionCode(): Long {
        return try {
            val info = app.packageManager.getPackageInfo(app.packageName, 0)
            if (Build.VERSION.SDK_INT >= 28) {
                info.longVersionCode
            } else {
                @Suppress("DEPRECATION")
                info.versionCode.toLong()
            }
        } catch (_: Exception) {
            0L
        }
    }

    fun currentVersionName(): String {
        return try {
            app.packageManager.getPackageInfo(app.packageName, 0).versionName.orEmpty()
        } catch (_: Exception) {
            ""
        }
    }

    fun needsInstallPermission(): Boolean {
        return Build.VERSION.SDK_INT >= 26 && !app.packageManager.canRequestPackageInstalls()
    }

    fun installPermissionIntent(): Intent {
        return Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${app.packageName}"),
        )
    }

    fun ignoreCurrentForAuto() {
        val info = pendingInfo ?: return
        app.prefs.updateIgnoredCode = info.versionCode
        app.prefs.updateIgnoredAt = System.currentTimeMillis()
    }

    /**
     * Ask the desktop whether a newer APK is available. Automatic checks are
     * throttled and silent on network errors; manual checks report every state
     * so the Settings sheet can explain what happened.
     */
    fun checkForUpdate(manual: Boolean) {
        if (busy) return
        if (!manual && (
                state is UpdateState.NeedsPermission ||
                    state is UpdateState.Downloading ||
                    state is UpdateState.Ready ||
                    state is UpdateState.Installing
                )
        ) {
            return
        }
        if (!app.prefs.isPaired) {
            if (manual) setState(UpdateState.Failed("Pair with your desktop first."))
            return
        }
        val now = System.currentTimeMillis()
        if (!manual && now - app.prefs.updateLastCheckAt < AUTO_CHECK_INTERVAL_MS) return
        if (!manual) app.prefs.updateLastCheckAt = now

        busy = true
        setState(UpdateState.Checking)
        val server = app.prefs.serverUrl
        val token = app.prefs.token
        worker.execute {
            val result = app.api.androidUpdate(server, token)
            if (!result.ok) {
                busy = false
                if (manual) {
                    setState(UpdateState.Failed(result.error.ifBlank { "Could not check for updates." }))
                } else {
                    setState(UpdateState.Idle)
                }
                return@execute
            }
            val json = result.json
            if (json == null || !json.optBoolean("available", false)) {
                busy = false
                if (manual) {
                    val message = json?.optString("error", "").orEmpty().ifBlank {
                        "No Android build is available on the desktop yet."
                    }
                    setState(UpdateState.Failed(message))
                } else {
                    setState(UpdateState.Idle)
                }
                return@execute
            }
            val info = UpdateInfo(
                versionCode = json.optLong("version_code", 0L),
                versionName = json.optString("version_name", "").ifBlank { "new build" },
                size = json.optLong("size", 0L),
                sha256 = json.optString("sha256", "").lowercase(),
                apkUrl = json.optString("apk_url", "").ifBlank { "/api/mobile/v1/android/app.apk" },
            )
            if (info.versionCode <= currentVersionCode()) {
                busy = false
                cleanupFiles()
                pendingInfo = null
                if (manual) setState(UpdateState.UpToDate) else setState(UpdateState.Idle)
                return@execute
            }
            if (!manual && info.versionCode == app.prefs.updateIgnoredCode) {
                busy = false
                setState(UpdateState.Idle)
                return@execute
            }
            pendingInfo = info
            if (needsInstallPermission()) {
                busy = false
                setState(UpdateState.NeedsPermission(info))
                return@execute
            }
            busy = false
            startDownload(info)
        }
    }

    /** Called when MainActivity resumes after the user visited Android's install-permission screen. */
    fun onActivityResumed() {
        val info = pendingInfo ?: return
        if (state is UpdateState.NeedsPermission && !needsInstallPermission()) {
            startDownload(info)
        }
    }

    private fun startDownload(info: UpdateInfo) {
        if (busy) return
        busy = true
        pendingInfo = info
        setState(UpdateState.Downloading(info, 0L, info.size))
        val server = app.prefs.serverUrl
        val token = app.prefs.token
        worker.execute {
            var conn: HttpURLConnection? = null
            try {
                updateDir.mkdirs()
                if (partFile.exists()) partFile.delete()
                val url = if (info.apkUrl.startsWith("http://") || info.apkUrl.startsWith("https://")) {
                    info.apkUrl
                } else {
                    server + info.apkUrl
                }
                conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 8000
                    readTimeout = 60000
                    instanceFollowRedirects = false
                    useCaches = false
                    setRequestProperty("Accept", "application/vnd.android.package-archive")
                    setRequestProperty("Authorization", "Bearer $token")
                }
                val code = conn.responseCode
                if (code != 200) {
                    throw IllegalStateException("The desktop answered HTTP $code while sending the update.")
                }
                val declared = conn.contentLengthLong.takeIf { it > 0 } ?: info.size
                val digest = MessageDigest.getInstance("SHA-256")
                var downloaded = 0L
                var lastEmit = 0L
                conn.inputStream.use { input ->
                    partFile.outputStream().use { out ->
                        val buffer = ByteArray(128 * 1024)
                        while (true) {
                            val read = input.read(buffer)
                            if (read <= 0) break
                            out.write(buffer, 0, read)
                            digest.update(buffer, 0, read)
                            downloaded += read
                            val now = System.currentTimeMillis()
                            if (now - lastEmit >= 250) {
                                lastEmit = now
                                setState(UpdateState.Downloading(info, downloaded, declared))
                            }
                        }
                        out.flush()
                    }
                }
                val sha = digest.digest().joinToString("") { "%02x".format(it) }
                if (info.size > 0 && downloaded != info.size) {
                    throw IllegalStateException("The update download was incomplete.")
                }
                if (info.sha256.isNotBlank() && sha != info.sha256) {
                    throw IllegalStateException("The update download did not pass its integrity check.")
                }
                if (apkFile.exists()) apkFile.delete()
                if (!partFile.renameTo(apkFile)) {
                    partFile.copyTo(apkFile, overwrite = true)
                    partFile.delete()
                }
                busy = false
                setState(UpdateState.Ready(info))
            } catch (e: Exception) {
                partFile.delete()
                busy = false
                if (info.versionCode > 0) {
                    app.prefs.updateIgnoredCode = info.versionCode
                    app.prefs.updateIgnoredAt = System.currentTimeMillis()
                }
                setState(UpdateState.Failed(e.message ?: "Could not download the update."))
            } finally {
                try {
                    conn?.disconnect()
                } catch (_: Exception) {
                }
            }
        }
    }

    /**
     * Hand the verified APK to Android's PackageInstaller. Call only while
     * MainActivity is resumed so the confirmation screen can be shown.
     */
    fun installReady(activity: Activity) {
        val info = pendingInfo ?: return
        if (busy || state !is UpdateState.Ready || activity.isFinishing || activity.isDestroyed) return
        if (needsInstallPermission()) {
            setState(UpdateState.NeedsPermission(info))
            return
        }
        if (!apkFile.isFile || apkFile.length() <= 0L) {
            setState(UpdateState.Failed("The downloaded update is missing. Tap Check for updates to download it again."))
            return
        }
        busy = true
        setState(UpdateState.Installing(info))
        worker.execute {
            var sessionId = -1
            try {
                val installer = app.packageManager.packageInstaller
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                    setAppPackageName(app.packageName)
                    if (apkFile.length() > 0) setSize(apkFile.length())
                }
                sessionId = installer.createSession(params)
                val session = installer.openSession(sessionId)
                try {
                    apkFile.inputStream().use { input ->
                        session.openWrite("base.apk", 0, apkFile.length()).use { out ->
                            input.copyTo(out, 128 * 1024)
                            out.flush()
                            session.fsync(out)
                        }
                    }
                    val intent = Intent(app, UpdateInstallReceiver::class.java).apply {
                        setPackage(app.packageName)
                    }
                    val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                        if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                    val pending = PendingIntent.getBroadcast(app, sessionId, intent, flags)
                    session.commit(pending.intentSender)
                } finally {
                    session.close()
                }
                busy = false
            } catch (e: Exception) {
                if (sessionId != -1) {
                    try {
                        app.packageManager.packageInstaller.abandonSession(sessionId)
                    } catch (_: Exception) {
                    }
                }
                busy = false
                val info2 = pendingInfo
                if (info2 != null) {
                    app.prefs.updateIgnoredCode = info2.versionCode
                    app.prefs.updateIgnoredAt = System.currentTimeMillis()
                }
                setState(UpdateState.Failed(e.message ?: "Could not start the update installer."))
            }
        }
    }

    fun onInstallSuccess() {
        busy = false
        pendingInfo = null
        cleanupFiles()
        main.post {
            app.prefs.updateIgnoredCode = 0L
            setState(UpdateState.UpToDate)
        }
    }

    fun onInstallFailed(message: String) {
        busy = false
        val info = pendingInfo
        if (info != null) {
            app.prefs.updateIgnoredCode = info.versionCode
            app.prefs.updateIgnoredAt = System.currentTimeMillis()
        }
        setState(UpdateState.Failed(message))
    }

    private fun cleanupFiles() {
        try {
            if (apkFile.exists()) apkFile.delete()
            if (partFile.exists()) partFile.delete()
        } catch (_: Exception) {
        }
    }

    companion object {
        private const val AUTO_CHECK_INTERVAL_MS = 15_000L
    }
}
