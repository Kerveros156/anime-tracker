package com.animetracker.mobile

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject

data class OutboxItem(
    val id: Long,
    val eventId: String,
    val kind: String,
    val payload: JSONObject,
    val meta: JSONObject,
    val createdAt: Long,
)

data class StoredResponse(
    val id: Long,
    val browserTabId: Int,
    val clientTabId: String,
    val eventId: String,
    val seq: Int,
    val href: String,
    val response: JSONObject?,
    val error: String,
)

data class LibraryCache(val entries: JSONArray, val updatedAt: Long, val serverTime: String)

class OutboxStore(context: Context) : SQLiteOpenHelper(context, "tracker_mobile_queue.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE outbox (" +
                "id INTEGER PRIMARY KEY AUTOINCREMENT, " +
                "event_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, " +
                "meta TEXT NOT NULL, created_at INTEGER NOT NULL)"
        )
        db.execSQL("CREATE INDEX idx_outbox_event ON outbox(event_id)")
        db.execSQL(
            "CREATE TABLE responses (" +
                "id INTEGER PRIMARY KEY AUTOINCREMENT, browser_tab_id INTEGER NOT NULL, " +
                "client_tab_id TEXT NOT NULL, event_id TEXT NOT NULL, seq INTEGER NOT NULL, " +
                "href TEXT NOT NULL, response TEXT, error TEXT, created_at INTEGER NOT NULL)"
        )
        db.execSQL("CREATE INDEX idx_responses_event ON responses(event_id)")
        db.execSQL("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    @Synchronized
    fun enqueue(kind: String, payload: JSONObject, meta: JSONObject): OutboxItem {
        val eventId = payload.optString("event_id")
        val now = System.currentTimeMillis()
        val db = writableDatabase
        if (kind == "observe") {
            val coalesced = tryCoalesceObserve(db, payload, meta, eventId, now)
            if (coalesced != null) return coalesced
        }
        val values = ContentValues().apply {
            put("event_id", eventId)
            put("kind", kind)
            put("payload", payload.toString())
            put("meta", meta.toString())
            put("created_at", now)
        }
        val id = db.insert("outbox", null, values)
        trimQueue(db)
        return OutboxItem(id, eventId, kind, payload, meta, now)
    }

    private fun tryCoalesceObserve(
        db: SQLiteDatabase,
        payload: JSONObject,
        meta: JSONObject,
        eventId: String,
        now: Long,
    ): OutboxItem? {
        val mergeKey = observationMergeKey(meta, payload) ?: return null
        val group = ArrayList<OutboxItem>()
        db.rawQuery(
            "SELECT id, event_id, kind, payload, meta, created_at FROM outbox ORDER BY id DESC",
            null
        ).use { cursor ->
            while (cursor.moveToNext()) {
                val kind = cursor.getString(2)
                if (kind != "observe") break
                val itemPayload = JSONObject(cursor.getString(3))
                val itemMeta = JSONObject(cursor.getString(4))
                if (observationMergeKey(itemMeta, itemPayload) != mergeKey) break
                group.add(
                    OutboxItem(
                        cursor.getLong(0), cursor.getString(1), kind, itemPayload, itemMeta, cursor.getLong(5)
                    )
                )
            }
        }
        if (group.isEmpty()) return null
        val all = group.sortedBy { it.id } + OutboxItem(0, eventId, "observe", payload, meta, now)
        var completion: OutboxItem? = null
        var completionNumber = Double.NaN
        for (candidate in all) {
            if (!isObservationCompletion(candidate.payload)) continue
            val number = observationUnitNumber(candidate.payload)
            if (completion == null) {
                completion = candidate
                completionNumber = number
            } else if (!number.isNaN() && (completionNumber.isNaN() || number >= completionNumber)) {
                completion = candidate
                completionNumber = number
            } else if (number.isNaN() && completionNumber.isNaN()) {
                completion = candidate
            }
        }
        val ids = group.joinToString(",") { it.id.toString() }
        db.delete("outbox", "id IN ($ids)", null)
        val toInsert = ArrayList<OutboxItem>()
        if (completion != null && completion.eventId != eventId) {
            toInsert.add(completion.copy(id = 0))
        }
        val hasCompletion = completion != null && completion.eventId == eventId
        val newItem = OutboxItem(0, eventId, "observe", payload, meta, now)
        if (!hasCompletion || completion != null) {
            // Always keep the latest page state after a completion.
            if (completion == null || completion.eventId != eventId) toInsert.add(newItem)
        }
        if (toInsert.isEmpty()) toInsert.add(newItem)
        var lastId = 0L
        for (item in toInsert) {
            val values = ContentValues().apply {
                put("event_id", item.eventId)
                put("kind", item.kind)
                put("payload", item.payload.toString())
                put("meta", item.meta.toString())
                put("created_at", item.createdAt)
            }
            lastId = db.insert("outbox", null, values)
        }
        trimQueue(db)
        return toInsert.lastOrNull()?.copy(id = lastId)
    }

    private fun trimQueue(db: SQLiteDatabase) {
        val count = db.rawQuery("SELECT COUNT(*) FROM outbox", null).use { c ->
            if (c.moveToFirst()) c.getInt(0) else 0
        }
        val overflow = count - MAX_QUEUE
        if (overflow > 0) {
            db.execSQL(
                "DELETE FROM outbox WHERE id IN (SELECT id FROM outbox ORDER BY id ASC LIMIT ?)",
                arrayOf<Any>(overflow)
            )
        }
    }

    @Synchronized
    fun listOutbox(limit: Int = 60): List<OutboxItem> {
        val out = ArrayList<OutboxItem>()
        readableDatabase.rawQuery(
            "SELECT id, event_id, kind, payload, meta, created_at FROM outbox ORDER BY id ASC LIMIT ?",
            arrayOf(limit.toString())
        ).use { cursor ->
            while (cursor.moveToNext()) {
                try {
                    out.add(
                        OutboxItem(
                            cursor.getLong(0),
                            cursor.getString(1),
                            cursor.getString(2),
                            JSONObject(cursor.getString(3)),
                            JSONObject(cursor.getString(4)),
                            cursor.getLong(5),
                        )
                    )
                } catch (_: Exception) {
                }
            }
        }
        return out
    }

    @Synchronized
    fun countOutbox(): Int {
        return readableDatabase.rawQuery("SELECT COUNT(*) FROM outbox", null).use { c ->
            if (c.moveToFirst()) c.getInt(0) else 0
        }
    }

    @Synchronized
    fun removeOutbox(id: Long) {
        writableDatabase.delete("outbox", "id = ?", arrayOf(id.toString()))
    }

    @Synchronized
    fun addResponse(item: OutboxItem, response: JSONObject?, error: String = "") {
        val meta = item.meta
        val values = ContentValues().apply {
            put("browser_tab_id", meta.optInt("browserTabId", 0))
            put("client_tab_id", meta.optString("clientTabId", ""))
            put("event_id", item.eventId)
            put("seq", meta.optInt("contentSeq", 0))
            put("href", meta.optString("href", ""))
            put("response", response?.toString() ?: "")
            put("error", error)
            put("created_at", System.currentTimeMillis())
        }
        writableDatabase.insert("responses", null, values)
        // Keep the response table bounded even if the browser never drains it.
        writableDatabase.execSQL(
            "DELETE FROM responses WHERE id NOT IN (SELECT id FROM responses ORDER BY id DESC LIMIT 240)"
        )
    }

    @Synchronized
    fun takeResponseByEvent(eventId: String): StoredResponse? {
        val row = queryResponses("event_id = ?", arrayOf(eventId), "id ASC LIMIT 1").firstOrNull()
        if (row != null) deleteResponse(row.id)
        return row
    }

    @Synchronized
    fun drainResponses(): List<StoredResponse> {
        val rows = queryResponses(null, null, "id ASC LIMIT 120")
        if (rows.isNotEmpty()) {
            val ids = rows.joinToString(",") { it.id.toString() }
            writableDatabase.delete("responses", "id IN ($ids)", null)
        }
        return rows
    }

    private fun deleteResponse(id: Long) {
        writableDatabase.delete("responses", "id = ?", arrayOf(id.toString()))
    }

    private fun queryResponses(where: String?, args: Array<String>?, tail: String): List<StoredResponse> {
        val out = ArrayList<StoredResponse>()
        val sql = "SELECT id, browser_tab_id, client_tab_id, event_id, seq, href, response, error " +
            "FROM responses " + (if (where != null) "WHERE $where " else "") + "ORDER BY $tail"
        readableDatabase.rawQuery(sql, args).use { cursor ->
            while (cursor.moveToNext()) {
                val rawResponse = cursor.getString(6) ?: ""
                val response = if (rawResponse.isNotBlank()) {
                    try { JSONObject(rawResponse) } catch (_: Exception) { null }
                } else null
                out.add(
                    StoredResponse(
                        cursor.getLong(0),
                        cursor.getInt(1),
                        cursor.getString(2) ?: "",
                        cursor.getString(3) ?: "",
                        cursor.getInt(4),
                        cursor.getString(5) ?: "",
                        response,
                        cursor.getString(7) ?: "",
                    )
                )
            }
        }
        return out
    }

    @Synchronized
    fun clearAll() {
        val db = writableDatabase
        db.delete("outbox", null, null)
        db.delete("responses", null, null)
        db.delete("kv", null, null)
    }

    @Synchronized
    fun saveLibrary(json: JSONObject) {
        val values = ContentValues().apply {
            put("key", "library_json")
            put("value", json.toString())
        }
        writableDatabase.insertWithOnConflict("kv", null, values, SQLiteDatabase.CONFLICT_REPLACE)
        val at = ContentValues().apply {
            put("key", "library_at")
            put("value", System.currentTimeMillis().toString())
        }
        writableDatabase.insertWithOnConflict("kv", null, at, SQLiteDatabase.CONFLICT_REPLACE)
    }

    @Synchronized
    fun libraryCache(): LibraryCache? {
        var raw: String? = null
        var at = 0L
        readableDatabase.rawQuery("SELECT key, value FROM kv WHERE key IN ('library_json','library_at')", null).use { c ->
            while (c.moveToNext()) {
                if (c.getString(0) == "library_json") raw = c.getString(1)
                if (c.getString(0) == "library_at") at = c.getString(1).toLongOrNull() ?: 0L
            }
        }
        if (raw.isNullOrBlank()) return null
        return try {
            val json = JSONObject(raw)
            LibraryCache(json.optJSONArray("entries") ?: JSONArray(), at, json.optString("server_time"))
        } catch (_: Exception) {
            null
        }
    }

    companion object {
        const val MAX_QUEUE = 240

        private fun metaTabId(meta: JSONObject): String {
            if (meta.has("browserTabId") && !meta.isNull("browserTabId")) {
                return meta.opt("browserTabId")?.toString() ?: ""
            }
            return meta.optString("clientTabId", "")
        }

        fun observationMergeKey(meta: JSONObject, payload: JSONObject): String? {
            val tabId = metaTabId(meta)
            if (tabId.isBlank()) return null
            val facts = payload.optJSONObject("facts") ?: JSONObject()
            val unit = facts.optJSONObject("pageUnit") ?: JSONObject()
            val series = facts.optJSONObject("series") ?: JSONObject()
            val href = payload.optString("href", "")
            var site = ""
            try {
                val host = java.net.URI(href).host?.lowercase() ?: ""
                if (Regex("(^|\\.)weebcentral\\.com$").containsMatchIn(host)) site = "weeb"
                else if (Regex("(^|\\.)animepahe\\.[a-z]+$").containsMatchIn(host)) site = "anime"
            } catch (_: Exception) {
            }
            val raw = listOf(
                unit.optString("seriesKey", ""),
                series.optString("key", ""),
                unit.optString("seriesUrl", ""),
                series.optString("url", ""),
            ).firstOrNull { it.isNotBlank() }?.trim()?.lowercase() ?: ""
            if (site.isEmpty() || raw.isEmpty()) {
                return if (isObservationCompletion(payload)) null else "$tabId|page"
            }
            return "$tabId|$site:$raw"
        }

        fun observationUnitNumber(payload: JSONObject): Double {
            val facts = payload.optJSONObject("facts") ?: JSONObject()
            val unit = facts.optJSONObject("pageUnit") ?: return Double.NaN
            if (unit.has("number") && !unit.isNull("number")) {
                val n = unit.optDouble("number", Double.NaN)
                if (!n.isNaN()) return n
            }
            val label = unit.optString("label", "") + " " + unit.optString("title", "")
            val match = Regex("([0-9]+(?:\\.[0-9]+)?)").find(label) ?: return Double.NaN
            return match.groupValues[1].toDoubleOrNull() ?: Double.NaN
        }

        fun isObservationCompletion(payload: JSONObject): Boolean {
            val facts = payload.optJSONObject("facts") ?: JSONObject()
            val reader = facts.optJSONObject("reader")
            if (reader != null) {
                val available = reader.optBoolean("available", false)
                val ready = reader.optBoolean("ready", false)
                val atEnd = reader.optBoolean("atEnd", false)
                val scrolled = reader.optBoolean("scrolled", false)
                val dwelled = reader.optBoolean("dwelled", false)
                if (available && ready && atEnd && (scrolled || dwelled)) return true
            }
            val snapshots = payload.optJSONArray("snapshots") ?: return false
            for (i in 0 until snapshots.length()) {
                val snap = snapshots.optJSONObject(i) ?: continue
                val videos = snap.optJSONArray("videos") ?: continue
                for (j in 0 until videos.length()) {
                    val video = videos.optJSONObject(j) ?: continue
                    val duration = video.optDouble("duration", 0.0)
                    val position = video.optDouble("currentTime", 0.0)
                    if (video.optBoolean("ended", false)) return true
                    if (duration > 0.0 && position >= duration * 0.9 && position >= 5.0) return true
                }
            }
            return false
        }
    }
}
