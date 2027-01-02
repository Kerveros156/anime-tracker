package com.animetracker.mobile

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.widget.Toast

/** Receives PackageInstaller session results and opens Android's install prompt. */
class UpdateInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext as? TrackerApp ?: return
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty()
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirmation: Intent? = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_INTENT)
                }
                if (confirmation != null) {
                    confirmation.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    try {
                        context.startActivity(confirmation)
                    } catch (_: Exception) {
                        app.updater.onInstallFailed("Could not open the update installer.")
                    }
                } else {
                    app.updater.onInstallFailed("The update installer did not start.")
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                app.updater.onInstallSuccess()
                Toast.makeText(context, "Anime Tracker updated", Toast.LENGTH_SHORT).show()
            }
            else -> {
                val cancelled = status == PackageInstaller.STATUS_FAILURE_ABORTED
                val detail = when (status) {
                    PackageInstaller.STATUS_FAILURE_ABORTED -> "Update cancelled."
                    PackageInstaller.STATUS_FAILURE_BLOCKED -> "Update blocked by the system."
                    PackageInstaller.STATUS_FAILURE_CONFLICT -> "Update conflicts with the installed app."
                    PackageInstaller.STATUS_FAILURE_INCOMPATIBLE -> "Update is not compatible with this device."
                    PackageInstaller.STATUS_FAILURE_INVALID -> "The downloaded update was not valid."
                    PackageInstaller.STATUS_FAILURE_STORAGE -> "Not enough storage for the update."
                    PackageInstaller.STATUS_FAILURE_TIMEOUT -> "The update timed out."
                    else -> message.takeIf { it.isNotBlank() } ?: "Update failed."
                }
                app.updater.onInstallFailed(detail, userCancelled = cancelled)
                if (!cancelled) {
                    Toast.makeText(context, detail, Toast.LENGTH_SHORT).show()
                }
            }
        }
    }
}
