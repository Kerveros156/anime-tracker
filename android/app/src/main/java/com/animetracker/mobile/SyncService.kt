package com.animetracker.mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Keeps retrying queued phone activity while the desktop app is closed.
 *
 * WorkManager's 15-minute periodic window can be deferred by Doze, so while
 * the outbox is non-empty we run a low-priority foreground service with
 * exponential backoff. As soon as the desktop app opens, the queue drains and
 * the service stops itself.
 */
class SyncService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var loopJob: Job? = null
    private var wakeLock: PowerManager.WakeLock? = null

    private val app: TrackerApp? get() = applicationContext as? TrackerApp

    override fun onCreate() {
        super.onCreate()
        running = true
        ensureChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val queued = app?.store?.countOutbox() ?: 0
        val notification = buildNotification(queued)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                )
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (t: Throwable) {
            Log.w(TAG, "Could not enter foreground", t)
            stopSelf()
            return START_NOT_STICKY
        }
        acquireWakeLock()
        if (loopJob?.isActive != true) {
            loopJob = scope.launch { runLoop() }
        }
        return START_STICKY
    }

    private suspend fun runLoop() {
        var delayMs = INITIAL_BACKOFF_MS
        try {
            while (currentCoroutineContext().isActive) {
                val application = app ?: break
                if (!application.prefs.isPaired || application.sync.lastAuthFailed) break
                val queued = application.store.countOutbox()
                if (queued <= 0) break
                updateNotification(queued)
                val ok = try {
                    application.sync.syncNowForced()
                } catch (t: Throwable) {
                    Log.w(TAG, "Sync attempt failed", t)
                    false
                }
                val remaining = application.store.countOutbox()
                if (remaining <= 0) break
                if (application.sync.lastAuthFailed || !application.prefs.isPaired) break
                if (ok) {
                    // More than one batch is queued; keep going without a long pause.
                    delayMs = INITIAL_BACKOFF_MS
                    continue
                }
                delay(delayMs)
                delayMs = (delayMs * 2).coerceAtMost(MAX_BACKOFF_MS)
            }
        } finally {
            stopSelf()
        }
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java) ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Pending activity sync",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Waiting for the desktop app to accept queued phone activity."
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    private fun buildNotification(queued: Int): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val countText = if (queued == 1) "1 page saved" else "$queued pages saved"
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("Anime Tracker is waiting for your desktop")
            .setContentText("$countText on this phone. Syncs automatically when the desktop app opens.")
            .setContentIntent(openApp)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .build()
    }

    private fun updateNotification(queued: Int) {
        try {
            val manager = getSystemService(NotificationManager::class.java) ?: return
            manager.notify(NOTIFICATION_ID, buildNotification(queued))
        } catch (_: Exception) {
        }
    }

    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        try {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AnimeTracker:SyncService").apply {
                setReferenceCounted(false)
                acquire(WAKE_LOCK_TIMEOUT_MS)
            }
        } catch (t: Throwable) {
            Log.w(TAG, "Could not acquire wake lock", t)
        }
    }

    override fun onDestroy() {
        loopJob?.cancel()
        loopJob = null
        scope.cancel()
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: Exception) {
        }
        wakeLock = null
        running = false
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        private const val TAG = "SyncService"
        private const val CHANNEL_ID = "tracker-pending-sync"
        private const val NOTIFICATION_ID = 4107
        private const val INITIAL_BACKOFF_MS = 15_000L
        private const val MAX_BACKOFF_MS = 60_000L
        private const val WAKE_LOCK_TIMEOUT_MS = 6 * 60 * 60 * 1000L

        @Volatile
        private var running = false

        fun ensureRunning(context: Context) {
            val app = context.applicationContext as? TrackerApp ?: return
            if (running) return
            if (!app.prefs.isPaired || app.sync.lastAuthFailed) return
            if (app.store.countOutbox() <= 0) return
            val intent = Intent(app, SyncService::class.java)
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    app.startForegroundService(intent)
                } else {
                    app.startService(intent)
                }
            } catch (t: Throwable) {
                // Starting a foreground service from the background is
                // restricted on newer Android versions; WorkManager remains
                // as the fallback.
                Log.w(TAG, "Could not start sync service", t)
            }
        }

        fun stop(context: Context) {
            try {
                context.stopService(Intent(context, SyncService::class.java))
            } catch (_: Exception) {
            }
        }

        fun stopIfIdle(context: Context) {
            val app = context.applicationContext as? TrackerApp ?: return
            if (app.store.countOutbox() <= 0) stop(context)
        }
    }
}
