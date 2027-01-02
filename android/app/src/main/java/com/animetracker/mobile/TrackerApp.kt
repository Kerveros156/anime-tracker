package com.animetracker.mobile

import android.app.ActivityManager
import android.app.Application
import android.content.Context
import android.os.Build
import org.mozilla.geckoview.ContentBlocking
import org.mozilla.geckoview.GeckoRuntime
import org.mozilla.geckoview.GeckoRuntimeSettings
import java.io.File

class TrackerApp : Application() {
    lateinit var prefs: Prefs
        private set
    lateinit var store: OutboxStore
        private set
    lateinit var api: ApiClient
        private set
    lateinit var sync: SyncEngine
        private set

    // GeckoView is only created when the user opens the browser; the
    // WorkManager sync process must stay lightweight when running headless.
    val runtime: GeckoRuntime by lazy {
        val settings = GeckoRuntimeSettings.Builder()
            .javaScriptEnabled(true)
            .webFontsEnabled(true)
            .aboutConfigEnabled(false)
            .remoteDebuggingEnabled(false)
            .consoleOutput(false)
            .extensionsProcessEnabled(false)
            .contentBlocking(
                ContentBlocking.Settings.Builder()
                    .antiTracking(ContentBlocking.AntiTracking.STRICT)
                    .build()
            )
            .build()
        GeckoRuntime.create(this, settings)
    }

    val bridge: NativeBridge by lazy {
        NativeBridge(this, runtime).also { it.ensureExtension() }
    }

    val updater: Updater by lazy { Updater(this) }

    override fun onCreate() {
        super.onCreate()
        // GeckoView starts its content processes through services declared in
        // :tabN processes. Android creates this Application in each of those
        // processes too, but WorkManager is only initialized in the main
        // process, so scheduling sync there would crash page loading with
        // "WorkManager is not initialized properly". Only run tracker setup in
        // the main process.
        if (!isMainProcess()) return
        prefs = Prefs(this)
        store = OutboxStore(this)
        api = ApiClient()
        sync = SyncEngine(this)
        try {
            SyncScheduler.schedule(this)
        } catch (t: Throwable) {
            android.util.Log.w("AnimeTracker", "Could not schedule background sync", t)
        }
        if (prefs.isPaired) {
            sync.syncAsync()
            if (store.countOutbox() > 0) SyncService.ensureRunning(this)
        }
    }

    private fun isMainProcess(): Boolean = currentProcessName() == packageName

    private fun currentProcessName(): String {
        if (Build.VERSION.SDK_INT >= 28) {
            return Application.getProcessName() ?: packageName
        }
        try {
            val raw = File("/proc/self/cmdline").readText().trim('\u0000', '\n', ' ')
            if (raw.isNotBlank()) return raw
        } catch (_: Exception) {
        }
        try {
            val am = getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
            val pid = android.os.Process.myPid()
            val name = am?.runningAppProcesses?.firstOrNull { it.pid == pid }?.processName
            if (!name.isNullOrBlank()) return name
        } catch (_: Exception) {
        }
        return packageName
    }
}
