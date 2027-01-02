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
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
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
 * hosting or cloud relay is needed. Downloads resume with HTTP Range
 * requests after a network drop, and a completed download survives the
 * activity being recreated. Android still shows its standard "update this
 * app?" confirmation (and asks once for install permission).
 */
class Updater(private val app: TrackerApp) {
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val listeners = CopyOnWriteArraySet<(UpdateState) -> Unit>()

    private val updateDir: File get() = File(app.filesDir, "updates")
    private val apkFile: File get() = File(updateDir, "update.apk")

    @Volatile
    var state: UpdateState = UpdateState.Idle
        private set

    @Volatile
    private var pendingInfo: UpdateInfo? = null

    @Volatile
    private var busy = false

    @Volatile
    private var generation = 0

    @Volatile
    private var activeConnection: HttpURLConnection? = null

    @Volatile
    private var awaitingPermissionReturn = false

    init {
        restoreState()
    }

    fun addListener(listener: (UpdateState) -> Unit) {
        listeners.add(listener)
    }

    fun removeListener(listener: (UpdateState) -> Unit) {
        listeners.remove(listener)
    }

    private fun setState(next: UpdateState) {
        state = next
        main.post {
            // Skip stale progress events that were queued before a newer state.
            if (state == next) listeners.forEach { it(next) }
        }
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

    /** Remember that the user left for Android settings so returning without granting is not a nag loop. */
    fun notePermissionSettingsOpened() {
        awaitingPermissionReturn = true
    }

    fun ignoreCurrentForAuto() {
        val info = pendingInfo ?: return
        app.prefs.updateIgnoredCode = info.versionCode
        if (state is UpdateState.NeedsPermission) {
            setState(UpdateState.Idle)
        }
    }

    /** Drop downloaded files and update bookkeeping (used when unpairing the phone). */
    fun reset() {
        generation++
        busy = false
        awaitingPermissionReturn = false
        try {
            activeConnection?.disconnect()
        } catch (_: Exception) {
        }
        activeConnection = null
        pendingInfo = null
        clearReadyInfo()
        cleanupUpdateDir()
        app.prefs.updateIgnoredCode = 0L
        app.prefs.updateRetryAt = 0L
        app.prefs.updateLastCheckAt = 0L
        setState(UpdateState.Idle)
    }

    /**
     * Ask the desktop whether a newer APK is available. Automatic checks are
     * throttled and silent on network errors; manual checks report every state
     * so the Settings sheet can explain what happened.
     */
    fun checkForUpdate(manual: Boolean) {
        if (busy) return
        val current = state
        if (current is UpdateState.Downloading ||
            current is UpdateState.Installing ||
            current is UpdateState.Ready
        ) {
            return
        }
        if (current is UpdateState.NeedsPermission && !manual) return
        if (!app.prefs.isPaired) {
            if (manual) setState(UpdateState.Failed("Pair with your desktop first."))
            return
        }
        val now = System.currentTimeMillis()
        if (!manual) {
            if (now < app.prefs.updateRetryAt) return
            if (now - app.prefs.updateLastCheckAt < AUTO_CHECK_INTERVAL_MS) return
            app.prefs.updateLastCheckAt = now
        } else {
            app.prefs.updateRetryAt = 0L
        }

        busy = true
        val gen = generation
        setState(UpdateState.Checking)
        val server = app.prefs.serverUrl
        val token = app.prefs.token
        worker.execute {
            if (gen != generation) return@execute
            val result = app.api.androidUpdate(server, token)
            if (gen != generation) return@execute
            if (!result.ok) {
                busy = false
                if (manual) {
                    setState(UpdateState.Failed(result.error.ifBlank { "Could not check for updates." }))
                } else {
                    app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
                    setState(UpdateState.Idle)
                }
                return@execute
            }
            val json = result.json
            if (json == null || !json.optBoolean("available", false)) {
                busy = false
                app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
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
            if (info.versionCode <= 0L || info.sha256.length != 64) {
                busy = false
                app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
                if (manual) {
                    setState(UpdateState.Failed("The desktop sent incomplete update metadata. Rebuild the APK."))
                } else {
                    setState(UpdateState.Idle)
                }
                return@execute
            }
            if (info.versionCode <= currentVersionCode()) {
                busy = false
                pendingInfo = null
                clearReadyInfo()
                cleanupUpdateDir()
                app.prefs.updateIgnoredCode = 0L
                app.prefs.updateRetryAt = 0L
                if (manual) setState(UpdateState.UpToDate) else setState(UpdateState.Idle)
                return@execute
            }
            if (!manual && info.versionCode == app.prefs.updateIgnoredCode) {
                busy = false
                setState(UpdateState.Idle)
                return@execute
            }
            pendingInfo = info
            app.prefs.updateIgnoredCode = 0L
            if (needsInstallPermission()) {
                busy = false
                setState(UpdateState.NeedsPermission(info))
                return@execute
            }
            busy = false
            startDownload(info, gen)
        }
    }

    /** Called when MainActivity resumes after the user visited Android's install-permission screen. */
    fun onActivityResumed() {
        val info = pendingInfo ?: return
        if (state !is UpdateState.NeedsPermission) return
        if (!needsInstallPermission()) {
            awaitingPermissionReturn = false
            startDownload(info, generation)
        } else if (awaitingPermissionReturn) {
            // The user came back from settings without allowing installs.
            // Do not reopen the prompt until a new build arrives.
            awaitingPermissionReturn = false
            app.prefs.updateIgnoredCode = info.versionCode
            setState(UpdateState.Idle)
        }
    }

    private fun startDownload(info: UpdateInfo, gen: Int) {
        if (gen != generation) return
        if (busy) return
        busy = true
        pendingInfo = info
        awaitingPermissionReturn = false
        setState(UpdateState.Downloading(info, 0L, info.size))
        val server = app.prefs.serverUrl
        val token = app.prefs.token
        worker.execute {
            performDownload(info, gen, server, token, partFileFor(info))
        }
    }

    private fun openApkConnection(url: String, token: String, offset: Long): HttpURLConnection {
        return (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 8000
            readTimeout = 60000
            instanceFollowRedirects = false
            useCaches = false
            setRequestProperty("Accept", "application/vnd.android.package-archive")
            setRequestProperty("Authorization", "Bearer $token")
            if (offset > 0) setRequestProperty("Range", "bytes=$offset-")
        }
    }

    private fun performDownload(
        info: UpdateInfo,
        gen: Int,
        server: String,
        token: String,
        part: File,
    ) {
        var conn: HttpURLConnection? = null
        try {
            if (gen != generation) return
            updateDir.mkdirs()
            // Only one partial download is useful; drop leftovers from older builds.
            updateDir.listFiles()?.forEach { file ->
                if (file.name.endsWith(".part") && file.name != part.name) {
                    file.delete()
                }
            }
            var offset = if (part.isFile) part.length() else 0L
            if (info.size > 0 && offset > info.size) {
                part.delete()
                offset = 0L
            }
            if (offset > 0 && info.size > 0 && offset == info.size) {
                if (fileSha256(part) == info.sha256) {
                    finishDownload(part, info, gen)
                    return
                }
                part.delete()
                offset = 0L
            }
            if (info.size > 0) {
                val remaining = (info.size - offset).coerceAtLeast(0L)
                val usable = try {
                    updateDir.usableSpace
                } catch (_: Exception) {
                    Long.MAX_VALUE
                }
                if (usable in 1 until remaining + 16L * 1024 * 1024) {
                    throw IllegalStateException("Not enough free storage for the update.")
                }
            }
            val url = if (info.apkUrl.startsWith("http://") || info.apkUrl.startsWith("https://")) {
                info.apkUrl
            } else {
                server + info.apkUrl
            }

            var attempt = 0
            while (true) {
                if (gen != generation) return
                attempt++
                val candidate = openApkConnection(url, token, offset)
                conn = candidate
                activeConnection = candidate
                val code = candidate.responseCode
                if (code == 206 && offset > 0) {
                    val contentRange = candidate.getHeaderField("Content-Range").orEmpty()
                    if (contentRange.startsWith("bytes $offset-")) {
                        break
                    }
                    candidate.disconnect()
                    if (activeConnection === candidate) activeConnection = null
                    conn = null
                    part.delete()
                    offset = 0L
                    if (attempt >= 2) {
                        throw IllegalStateException("The desktop did not honor the download range.")
                    }
                    continue
                }
                if (code == 416 && offset > 0) {
                    candidate.disconnect()
                    if (activeConnection === candidate) activeConnection = null
                    conn = null
                    part.delete()
                    offset = 0L
                    if (attempt >= 2) {
                        throw IllegalStateException("The desktop could not resume the download.")
                    }
                    continue
                }
                if (code == 200) {
                    if (offset > 0) {
                        part.delete()
                        offset = 0L
                    }
                    break
                }
                throw IllegalStateException("The desktop answered HTTP $code while sending the update.")
            }

            val active = conn ?: throw IllegalStateException("Could not start the update download.")
            val declared = active.contentLengthLong.takeIf { it > 0 }?.let { it + offset } ?: info.size
            val digest = MessageDigest.getInstance("SHA-256")
            if (offset > 0) {
                FileInputStream(part).use { seed ->
                    val buffer = ByteArray(128 * 1024)
                    while (true) {
                        val read = seed.read(buffer)
                        if (read <= 0) break
                        digest.update(buffer, 0, read)
                    }
                }
            }
            var downloaded = offset
            var lastEmit = 0L
            if (gen != generation) return
            setState(UpdateState.Downloading(info, downloaded, declared))
            active.inputStream.use { input ->
                FileOutputStream(part, offset > 0).use { out ->
                    val buffer = ByteArray(128 * 1024)
                    while (true) {
                        if (gen != generation) return
                        val read = input.read(buffer)
                        if (read <= 0) break
                        out.write(buffer, 0, read)
                        digest.update(buffer, 0, read)
                        downloaded += read
                        val now = System.currentTimeMillis()
                        if (now - lastEmit >= 250) {
                            lastEmit = now
                            if (gen != generation) return
                            setState(UpdateState.Downloading(info, downloaded, declared))
                        }
                    }
                    out.flush()
                }
            }
            if (gen != generation) return
            val sha = digest.digest().joinToString("") { "%02x".format(it) }
            if (info.size > 0 && downloaded != info.size) {
                throw IllegalStateException("The update download was incomplete. It will resume next time.")
            }
            if (sha != info.sha256) {
                part.delete()
                throw IllegalStateException("The update download did not pass its integrity check.")
            }
            finishDownload(part, info, gen)
        } catch (e: Exception) {
            if (gen != generation) return
            busy = false
            app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
            setState(UpdateState.Failed(e.message ?: "Could not download the update."))
        } finally {
            try {
                if (conn != null && activeConnection === conn) activeConnection = null
                conn?.disconnect()
            } catch (_: Exception) {
            }
            if (gen != generation) {
                try {
                    part.delete()
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun finishDownload(part: File, info: UpdateInfo, gen: Int) {
        if (gen != generation) return
        val apk = apkFile
        if (apk.exists()) apk.delete()
        if (!part.renameTo(apk)) {
            part.copyTo(apk, overwrite = true)
            part.delete()
        }
        if (gen != generation) {
            apk.delete()
            return
        }
        pendingInfo = info
        app.prefs.updateReadyInfo = encodeInfo(info)
        app.prefs.updateIgnoredCode = 0L
        app.prefs.updateRetryAt = 0L
        busy = false
        setState(UpdateState.Ready(info))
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
            clearReadyInfo()
            cleanupUpdateDir()
            pendingInfo = null
            setState(UpdateState.Failed("The downloaded update is missing. Tap Check for updates to download it again."))
            return
        }
        busy = true
        val gen = generation
        setState(UpdateState.Installing(info))
        worker.execute {
            if (gen != generation) return@execute
            var sessionId = -1
            try {
                if (info.size > 0 && apkFile.length() != info.size) {
                    throw IllegalStateException("The downloaded update is incomplete. Tap Check for updates to download it again.")
                }
                if (fileSha256(apkFile) != info.sha256) {
                    cleanupUpdateDir()
                    clearReadyInfo()
                    throw IllegalStateException("The downloaded update was corrupted. Tap Check for updates to download it again.")
                }
                val installer = app.packageManager.packageInstaller
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                    setAppPackageName(app.packageName)
                    setSize(apkFile.length())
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
                if (gen == generation) busy = false
            } catch (e: Exception) {
                if (sessionId != -1) {
                    try {
                        app.packageManager.packageInstaller.abandonSession(sessionId)
                    } catch (_: Exception) {
                    }
                }
                if (gen != generation) return@execute
                busy = false
                val info2 = pendingInfo
                if (info2 != null) {
                    app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
                }
                clearReadyInfo()
                cleanupUpdateDir()
                pendingInfo = null
                setState(UpdateState.Failed(e.message ?: "Could not start the update installer."))
            }
        }
    }

    fun onInstallSuccess() {
        busy = false
        awaitingPermissionReturn = false
        pendingInfo = null
        clearReadyInfo()
        cleanupUpdateDir()
        app.prefs.updateIgnoredCode = 0L
        app.prefs.updateRetryAt = 0L
        main.post {
            setState(UpdateState.UpToDate)
        }
    }

    fun onInstallFailed(message: String, userCancelled: Boolean = false) {
        busy = false
        awaitingPermissionReturn = false
        val info = pendingInfo
        if (userCancelled && info != null) {
            app.prefs.updateIgnoredCode = info.versionCode
        } else {
            app.prefs.updateRetryAt = System.currentTimeMillis() + FAILED_RETRY_MS
        }
        pendingInfo = null
        clearReadyInfo()
        cleanupUpdateDir()
        setState(UpdateState.Failed(message))
    }

    private fun partFileFor(info: UpdateInfo): File {
        val prefix = info.sha256.take(8).ifBlank { "nosha" }
        return File(updateDir, "update-${info.versionCode}-$prefix.apk.part")
    }

    private fun encodeInfo(info: UpdateInfo): String {
        return JSONObject().apply {
            put("version_code", info.versionCode)
            put("version_name", info.versionName)
            put("size", info.size)
            put("sha256", info.sha256)
            put("apk_url", info.apkUrl)
        }.toString()
    }

    private fun readReadyInfo(): UpdateInfo? {
        val raw = app.prefs.updateReadyInfo
        if (raw.isBlank()) return null
        return try {
            val json = JSONObject(raw)
            val code = json.optLong("version_code", 0L)
            val sha = json.optString("sha256", "").lowercase()
            if (code <= 0L || sha.length != 64) return null
            UpdateInfo(
                versionCode = code,
                versionName = json.optString("version_name", "").ifBlank { "new build" },
                size = json.optLong("size", 0L),
                sha256 = sha,
                apkUrl = json.optString("apk_url", "").ifBlank { "/api/mobile/v1/android/app.apk" },
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun clearReadyInfo() {
        app.prefs.updateReadyInfo = ""
    }

    private fun restoreState() {
        val dir = updateDir
        if (!dir.isDirectory) {
            clearReadyInfo()
            return
        }
        val info = readReadyInfo()
        val apk = apkFile
        if (info != null &&
            info.versionCode > currentVersionCode() &&
            apk.isFile &&
            apk.length() > 0 &&
            (info.size <= 0L || apk.length() == info.size)
        ) {
            pendingInfo = info
            state = UpdateState.Ready(info)
            dir.listFiles()?.forEach { file -> if (file != apk) file.delete() }
            return
        }
        clearReadyInfo()
        if (apk.exists()) apk.delete()
        val now = System.currentTimeMillis()
        dir.listFiles()?.forEach { file ->
            val keepPartial = file.name.startsWith("update-") &&
                file.name.endsWith(".apk.part") &&
                file.length() > 0 &&
                now - file.lastModified() <= PART_MAX_AGE_MS
            if (!keepPartial) file.delete()
        }
    }

    private fun fileSha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun cleanupUpdateDir() {
        try {
            updateDir.listFiles()?.forEach { it.delete() }
        } catch (_: Exception) {
        }
    }

    companion object {
        private const val AUTO_CHECK_INTERVAL_MS = 15_000L
        private const val FAILED_RETRY_MS = 2 * 60 * 1000L
        private const val PART_MAX_AGE_MS = 24 * 60 * 60 * 1000L
    }
}
