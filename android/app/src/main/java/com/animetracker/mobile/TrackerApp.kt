package com.animetracker.mobile

import android.app.Application
import org.mozilla.geckoview.ContentBlocking
import org.mozilla.geckoview.GeckoRuntime
import org.mozilla.geckoview.GeckoRuntimeSettings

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

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        store = OutboxStore(this)
        api = ApiClient()
        sync = SyncEngine(this)
        SyncScheduler.schedule(this)
        if (prefs.isPaired) {
            sync.syncAsync()
            if (store.countOutbox() > 0) SyncService.ensureRunning(this)
        }
    }
}
