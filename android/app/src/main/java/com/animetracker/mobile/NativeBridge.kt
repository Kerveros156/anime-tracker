package com.animetracker.mobile

import android.os.Handler
import android.os.Looper
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import org.mozilla.gecko.util.GeckoBundle
import org.mozilla.geckoview.GeckoResult
import org.mozilla.geckoview.GeckoRuntime
import org.mozilla.geckoview.WebExtension
import java.util.concurrent.Executors

/**
 * Connects the built-in GeckoView page-tracking extension to the native
 * durable outbox.  The extension never receives the device token; it only
 * hands sanitized observations/actions to this bridge and receives server
 * overlays back.
 */
class NativeBridge(private val app: TrackerApp, private val runtime: GeckoRuntime) {
    private val executor = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())

    @Volatile
    var ready: Boolean = false
        private set
    private val readyCallbacks = ArrayList<() -> Unit>()

    private val delegate = object : WebExtension.MessageDelegate {
        override fun onMessage(name: String, message: Any, sender: WebExtension.MessageSender): GeckoResult<Any> {
            val result = GeckoResult<Any>()
            executor.execute {
                try {
                    // Gecko's EventCallback only accepts GeckoBundle (or JSON
                    // primitives) as a Java callback result; JSONObject is
                    // silently rejected before it reaches the extension.
                    result.complete(GeckoBundle.fromJSONObject(handleMessage(message)))
                } catch (t: Throwable) {
                    Log.w(TAG, "Native message failed", t)
                    val error = JSONObject().apply {
                        put("ok", false)
                        put("error", t.message ?: "Native bridge error")
                    }
                    try {
                        result.complete(GeckoBundle.fromJSONObject(error))
                    } catch (inner: Throwable) {
                        result.complete(null)
                    }
                }
            }
            return result
        }
    }

    fun ensureExtension() {
        try {
            runtime.webExtensionController
                .ensureBuiltIn("resource://android/assets/extension/", EXTENSION_ID)
                .accept(
                    { extension ->
                        if (extension != null) {
                            main.post {
                                try {
                                    extension.setMessageDelegate(delegate, "tracker")
                                    markReady()
                                } catch (t: Throwable) {
                                    Log.w(TAG, "Could not register message delegate", t)
                                    scheduleRetry()
                                }
                            }
                        } else {
                            scheduleRetry()
                        }
                    },
                    { error ->
                        Log.w(TAG, "Built-in extension setup failed", error)
                        scheduleRetry()
                    }
                )
        } catch (t: Throwable) {
            Log.w(TAG, "Could not start built-in extension setup", t)
            scheduleRetry()
        }
    }

    private fun scheduleRetry() {
        main.postDelayed({ ensureExtension() }, 1500)
    }

    private fun markReady() {
        if (ready) return
        ready = true
        val callbacks = synchronized(readyCallbacks) {
            val copy = readyCallbacks.toList()
            readyCallbacks.clear()
            copy
        }
        main.post { callbacks.forEach { it() } }
    }

    fun whenReady(callback: () -> Unit) {
        if (ready) {
            main.post(callback)
            return
        }
        synchronized(readyCallbacks) {
            if (ready) main.post(callback) else readyCallbacks.add(callback)
        }
    }

    private fun handleMessage(message: Any?): JSONObject {
        val obj = when (message) {
            is JSONObject -> message
            is GeckoBundle -> try { message.toJSONObject() } catch (_: Exception) { JSONObject() }
            is Map<*, *> -> JSONObject(message)
            is String -> try { JSONObject(message) } catch (_: Exception) { JSONObject() }
            else -> JSONObject()
        }
        return when (obj.optString("type")) {
            "event" -> handleEvent(obj)
            "drainResponses" -> handleDrain()
            "ping" -> {
                if (app.prefs.isPaired) app.sync.syncAsync()
                JSONObject().put("ok", true)
            }
            else -> JSONObject().put("ok", false).put("error", "Unknown message type")
        }
    }

    private fun handleEvent(obj: JSONObject): JSONObject {
        val kind = obj.optString("kind", "observe")
        val payload = obj.optJSONObject("payload") ?: JSONObject()
        val meta = obj.optJSONObject("meta") ?: JSONObject()
        val eventId = payload.optString("event_id", "")
        if (eventId.isBlank() || (kind != "observe" && kind != "action")) {
            return JSONObject().put("ok", false).put("error", "Invalid event payload")
        }
        app.store.enqueue(kind, payload, meta)
        if (app.prefs.isPaired) {
            // Never block the extension bridge (or the other queued bridge
            // messages) on a network attempt; the page polls for the stored
            // response as soon as sync completes.
            app.sync.syncAsync()
        }
        val stored = app.store.takeResponseByEvent(eventId)
        if (stored != null) {
            val out = JSONObject()
            out.put("ok", stored.error.isBlank())
            out.put("queued", false)
            out.put("response", stored.response ?: JSONObject.NULL)
            if (stored.error.isNotBlank()) out.put("error", stored.error)
            return out
        }
        val stillQueued = app.store.listOutbox(OutboxStore.MAX_QUEUE).any { it.eventId == eventId }
        return JSONObject().apply {
            put("ok", true)
            put("queued", stillQueued)
            put("response", JSONObject.NULL)
        }
    }

    private fun handleDrain(): JSONObject {
        val rows = app.store.drainResponses()
        val array = JSONArray()
        for (row in rows) {
            array.put(
                JSONObject().apply {
                    put("browserTabId", row.browserTabId)
                    put("clientTabId", row.clientTabId)
                    put("seq", row.seq)
                    put("href", row.href)
                    put("response", row.response ?: JSONObject.NULL)
                    put("error", row.error)
                }
            )
        }
        return JSONObject().apply {
            put("ok", true)
            put("responses", array)
        }
    }

    companion object {
        private const val TAG = "NativeBridge"
        const val EXTENSION_ID = "tracker-android@animetracker.local"
    }
}
