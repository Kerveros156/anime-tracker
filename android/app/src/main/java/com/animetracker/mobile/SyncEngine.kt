package com.animetracker.mobile

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/** In-process notification so open screens refresh right after a background sync. */
object SyncBus {
    private val listeners = CopyOnWriteArraySet<() -> Unit>()
    private val main = Handler(Looper.getMainLooper())

    fun addListener(listener: () -> Unit) {
        listeners.add(listener)
    }

    fun removeListener(listener: () -> Unit) {
        listeners.remove(listener)
    }

    fun notifyChanged() {
        if (listeners.isEmpty()) return
        main.post { listeners.forEach { it() } }
    }
}

class SyncEngine(private val context: Context) {
    private val app: TrackerApp get() = context.applicationContext as TrackerApp
    private val prefs: Prefs get() = app.prefs
    private val store: OutboxStore get() = app.store
    private val api: ApiClient get() = app.api
    private val lock = ReentrantLock()

    @Volatile
    private var lastFailureAt = 0L

    @Volatile
    var lastSyncSucceeded = false
        private set

    @Volatile
    var lastAuthFailed = false
        private set

    /**
     * Send queued events in order, then refresh the native home library.
     * Safe to call from any thread; concurrent callers wait for the active pass.
     */
    fun syncNow(): Boolean {
        if (!prefs.isPaired) return false
        lock.lock()
        try {
            val now = System.currentTimeMillis()
            if (now - lastFailureAt in 0 until OFFLINE_BACKOFF_MS) {
                return false
            }
            return doSync()
        } finally {
            lock.unlock()
        }
    }

    /** Force a manual refresh even if a recent automatic attempt was offline. */
    fun syncNowForced(): Boolean {
        lock.withLock {
            lastFailureAt = 0L
            return if (prefs.isPaired) doSync() else false
        }
    }

    private fun doSync(): Boolean {
        val server = prefs.serverUrl
        val token = prefs.token
        if (server.isBlank() || token.isBlank()) return false
        var networkFailed = false
        var authFailed = false
        var changed = false

        val items = store.listOutbox(80)
        for (item in items) {
            val result = api.event(server, token, item.kind, item.payload)
            if (result.ok) {
                store.removeOutbox(item.id)
                store.addResponse(item, result.json ?: JSONObject())
                changed = true
                continue
            }
            val status = result.status
            if (status == 401 || status == 403) {
                prefs.lastError = "Pairing is no longer valid. Generate a new code on the desktop app and pair again."
                authFailed = true
                break
            }
            if (status in 400..499 && status != 408 && status != 425 && status != 429) {
                // This event can never succeed; drop it so the queue cannot get stuck.
                store.removeOutbox(item.id)
                store.addResponse(item, null, result.error)
                prefs.lastError = result.error
                changed = true
                continue
            }
            prefs.lastError = result.error.ifBlank { "Could not reach the desktop app. Will retry." }
            networkFailed = true
            break
        }

        if (!authFailed && !networkFailed) {
            val library = api.library(server, token)
            if (library.ok && library.json != null) {
                store.saveLibrary(library.json)
                prefs.lastSyncAt = System.currentTimeMillis()
                prefs.lastError = ""
                changed = true
            } else if (library.status == 401 || library.status == 403) {
                prefs.lastError = "Pairing is no longer valid. Generate a new code on the desktop app and pair again."
                authFailed = true
            } else {
                prefs.lastError = library.error.ifBlank { "Could not reach the desktop app. Will retry." }
                networkFailed = true
            }
        }

        val success = !networkFailed && !authFailed
        lastSyncSucceeded = success
        lastAuthFailed = authFailed
        lastFailureAt = if (success) 0L else System.currentTimeMillis()
        if (success) prefs.lastError = ""
        if (changed || !success) SyncBus.notifyChanged()
        val remaining = store.countOutbox()
        if (authFailed) {
            SyncService.stop(context)
        } else if (remaining > 0) {
            SyncService.ensureRunning(context)
        } else {
            SyncService.stopIfIdle(context)
        }
        return success
    }

    fun syncAsync(forced: Boolean = false) {
        Thread {
            try {
                if (forced) syncNowForced() else syncNow()
            } catch (_: Exception) {
            }
        }.start()
    }

    fun onPaired() {
        lastFailureAt = 0L
        lastAuthFailed = false
        prefs.lastError = ""
    }

    fun clearLocalState() {
        store.clearAll()
        prefs.lastSyncAt = 0L
        prefs.lastError = ""
        lastFailureAt = 0L
        lastAuthFailed = false
        SyncService.stop(context)
        SyncBus.notifyChanged()
    }

    companion object {
        private const val OFFLINE_BACKOFF_MS = 8000L
    }
}
