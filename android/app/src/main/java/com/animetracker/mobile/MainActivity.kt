package com.animetracker.mobile

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

class MainActivity : Activity() {
    private val app: TrackerApp get() = application as TrackerApp
    private lateinit var statusText: TextView
    private lateinit var pairButton: Button
    private lateinit var syncButton: Button
    private lateinit var addButton: Button
    private lateinit var settingsButton: Button
    private lateinit var listView: ListView
    private lateinit var emptyView: LinearLayout
    private lateinit var emptyTitle: TextView
    private lateinit var emptyBody: TextView
    private lateinit var adapter: LibraryAdapter
    private lateinit var filterAll: TextView
    private lateinit var filterAnime: TextView
    private lateinit var filterManga: TextView

    private var filter = "ALL"
    private var allEntries: JSONArray = JSONArray()
    private val main = Handler(Looper.getMainLooper())
    private val busListener: () -> Unit = { refresh() }
    private val pollRunnable = object : Runnable {
        override fun run() {
            if (app.prefs.isPaired) app.sync.syncAsync()
            refresh()
            main.postDelayed(this, 20000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (
            android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 4107)
        }
        buildUi()
        adapter = LibraryAdapter(this)
        listView.adapter = adapter
    }

    override fun onStart() {
        super.onStart()
        SyncBus.addListener(busListener)
        main.post(pollRunnable)
        refresh()
    }

    override fun onStop() {
        super.onStop()
        SyncBus.removeListener(busListener)
        main.removeCallbacks(pollRunnable)
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(color(R.color.paper))
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(16), dp(18), dp(8))
        }
        val titleRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val title = TextView(this).apply {
            text = "Anime Tracker"
            textSize = 26f
            setTypeface(typeface, Typeface.BOLD)
            setTextColor(color(R.color.ink))
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        settingsButton = pillButton("Settings", filled = false)
        settingsButton.setOnClickListener { showSettingsDialog() }
        titleRow.addView(title)
        titleRow.addView(settingsButton)
        header.addView(titleRow)

        statusText = TextView(this).apply {
            textSize = 12.5f
            setTextColor(color(R.color.ink_muted))
            setPadding(0, dp(4), 0, dp(10))
        }
        header.addView(statusText)

        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        pairButton = pillButton("Pair with desktop", filled = true)
        pairButton.setOnClickListener { showPairDialog(app.prefs.serverUrl) }
        syncButton = pillButton("Sync now", filled = false)
        syncButton.setOnClickListener {
            app.sync.syncAsync(forced = true)
            Toast.makeText(this, "Syncing with desktop...", Toast.LENGTH_SHORT).show()
            main.postDelayed({ refresh() }, 900)
        }
        addButton = pillButton("+ Add title", filled = true)
        addButton.setOnClickListener { showAddDialog() }
        actions.addView(pairButton)
        actions.addView(syncButton)
        actions.addView(addButton)
        header.addView(actions)

        val filters = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(18), dp(12), dp(18), dp(6))
        }
        filterAll = filterChip("All")
        filterAnime = filterChip("Anime")
        filterManga = filterChip("Manga")
        filterAll.setOnClickListener { setFilter("ALL") }
        filterAnime.setOnClickListener { setFilter("ANIME") }
        filterManga.setOnClickListener { setFilter("MANGA") }
        filters.addView(filterAll)
        filters.addView(filterAnime)
        filters.addView(filterManga)
        header.addView(filters)
        root.addView(header)

        val content = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        listView = ListView(this).apply {
            divider = android.graphics.drawable.ColorDrawable(Color.TRANSPARENT)
            dividerHeight = dp(2)
            clipToPadding = false
            setPadding(dp(12), dp(4), dp(12), dp(16))
            setBackgroundColor(Color.TRANSPARENT)
            setOnItemClickListener { _, _, position, _ ->
                val item = this@MainActivity.adapter.itemAt(position)
                openEntry(item)
            }
        }
        content.addView(listView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        emptyView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(34), dp(30), dp(34), dp(30))
        }
        emptyTitle = TextView(this).apply {
            textSize = 19f
            setTypeface(typeface, Typeface.BOLD)
            setTextColor(color(R.color.ink))
            gravity = Gravity.CENTER
        }
        emptyBody = TextView(this).apply {
            textSize = 14f
            setTextColor(color(R.color.ink_muted))
            gravity = Gravity.CENTER
            setPadding(0, dp(8), 0, dp(16))
            setLineSpacing(dp(3).toFloat(), 1f)
        }
        val emptyAction = pillButton("Open browser", filled = true)
        emptyAction.setOnClickListener { openBrowser("https://animepahe.pw/") }
        emptyView.addView(emptyTitle)
        emptyView.addView(emptyBody)
        emptyView.addView(emptyAction)
        content.addView(emptyView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        root.addView(content)
        setContentView(root)
    }

    private fun setFilter(value: String) {
        filter = value
        styleFilterChip(filterAll, value == "ALL")
        styleFilterChip(filterAnime, value == "ANIME")
        styleFilterChip(filterManga, value == "MANGA")
        applyFilter()
    }

    private fun refresh() {
        val paired = app.prefs.isPaired
        pairButton.visibility = if (paired) View.GONE else View.VISIBLE
        syncButton.visibility = if (paired) View.VISIBLE else View.GONE
        addButton.visibility = if (paired) View.VISIBLE else View.GONE
        val cache = app.store.libraryCache()
        allEntries = cache?.entries ?: JSONArray()
        applyFilter()
        if (!paired) {
            statusText.text = "Not paired yet. Start the desktop app, open Settings -> Phone tracking, then pair with a one-time code."
            return
        }
        val parts = ArrayList<String>()
        if (cache != null && cache.updatedAt > 0) {
            parts.add("Last synced " + relativeTime(cache.updatedAt))
        } else {
            parts.add("Paired with desktop")
        }
        val queued = app.store.countOutbox()
        if (queued > 0) parts.add("$queued queued")
        val error = app.prefs.lastError
        if (error.isNotBlank()) parts.add(error)
        statusText.text = parts.joinToString("  •  ")
        statusText.setTextColor(if (error.isNotBlank()) color(R.color.amber) else color(R.color.ink_muted))
    }

    private fun applyFilter() {
        val filtered = JSONArray()
        for (i in 0 until allEntries.length()) {
            val item = allEntries.optJSONObject(i) ?: continue
            if (filter == "ALL" || item.optString("media_type") == filter) filtered.put(item)
        }
        adapter.setItems(filtered)
        val paired = app.prefs.isPaired
        if (paired && filtered.length() == 0) {
            emptyTitle.text = if (allEntries.length() == 0) "Your list is empty" else "Nothing in this filter"
            emptyBody.text = if (allEntries.length() == 0) {
                "Add a title from the desktop app, or tap + Add title to open AnimePahe or WeebCentral and link a new series."
            } else {
                "Try the All filter or add another title."
            }
            emptyView.visibility = View.VISIBLE
        } else if (!paired) {
            emptyTitle.text = "Track on your phone, sync later"
            emptyBody.text = "Pair this app with your desktop once. Pages you watch or read are saved on the phone even while the desktop app is closed, and sync automatically when it opens again."
            emptyView.visibility = View.VISIBLE
        } else {
            emptyView.visibility = View.GONE
        }
    }

    private fun openEntry(item: JSONObject) {
        val url = item.optString("next_url", "")
        if (url.isBlank()) {
            Toast.makeText(this, "No next page for this title yet.", Toast.LENGTH_SHORT).show()
            return
        }
        if (!app.prefs.isPaired) {
            showPairDialog(app.prefs.serverUrl)
            return
        }
        openBrowser(url)
    }

    private fun openBrowser(url: String) {
        startActivity(Intent(this, BrowserActivity::class.java).putExtra("url", url))
    }

    private fun showAddDialog() {
        AlertDialog.Builder(this)
            .setTitle("Add a new title")
            .setItems(arrayOf("Anime (AnimePahe)", "Manga (WeebCentral)")) { _, which ->
                showAddSearchInput(which == 0)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showAddSearchInput(anime: Boolean) {
        val input = EditText(this).apply {
            hint = if (anime) "Anime title" else "Manga title"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
            setSingleLine(true)
        }
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(8), dp(22), 0)
            addView(input)
            addView(TextView(this@MainActivity).apply {
                text = "Search the site, open the matching series, then tap Add to my list in the Anime Tracker overlay."
                textSize = 12.5f
                setTextColor(color(R.color.ink_muted))
                setPadding(0, dp(8), 0, 0)
            })
        }
        AlertDialog.Builder(this)
            .setTitle(if (anime) "Find anime" else "Find manga")
            .setView(wrap)
            .setPositiveButton("Open search") { _, _ ->
                val query = input.text.toString().trim()
                if (query.isBlank()) return@setPositiveButton
                val encoded = Uri.encode(query)
                val url = if (anime) {
                    "https://animepahe.pw/?at_query=$encoded"
                } else {
                    "https://weebcentral.com/search?text=$encoded"
                }
                openBrowser(url)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showPairDialog(prefillUrl: String) {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(8), dp(22), 0)
        }
        val info = TextView(this).apply {
            text = "In the desktop app open Settings -> Phone tracking, turn it on, then Generate pairing code. Use the http:// address shown there (same Wi-Fi or Tailscale)."
            textSize = 13f
            setTextColor(color(R.color.ink_muted))
            setPadding(0, 0, 0, dp(10))
        }
        val urlInput = EditText(this).apply {
            hint = "http://192.168.1.20:8765"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(prefillUrl.ifBlank { "http://" })
            setSingleLine(true)
        }
        val codeInput = EditText(this).apply {
            hint = "6-digit pairing code"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
            setSingleLine(true)
        }
        val nameInput = EditText(this).apply {
            hint = "Device name"
            inputType = InputType.TYPE_CLASS_TEXT
            setText(android.os.Build.MODEL?.takeIf { it.isNotBlank() }?.let { "$it phone" } ?: "Android phone")
            setSingleLine(true)
        }
        val status = TextView(this).apply {
            textSize = 12.5f
            setTextColor(color(R.color.amber))
            setPadding(0, dp(8), 0, 0)
        }
        container.addView(info)
        container.addView(urlInput)
        container.addView(codeInput)
        container.addView(nameInput)
        container.addView(status)
        val dialog = AlertDialog.Builder(this)
            .setTitle("Pair with desktop")
            .setView(ScrollView(this).apply { addView(container) })
            .setPositiveButton("Pair", null)
            .setNegativeButton("Cancel", null)
            .create()
        dialog.setOnShowListener {
            val positive = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            positive.setOnClickListener {
                val serverUrl = Prefs.cleanServerUrl(urlInput.text.toString())
                val code = codeInput.text.toString().trim()
                val name = nameInput.text.toString().trim().ifBlank { "Android phone" }
                if (serverUrl.isBlank() || serverUrl == "http:") {
                    status.text = "Enter the desktop server URL first."
                    return@setOnClickListener
                }
                if (code.isBlank()) {
                    status.text = "Enter the pairing code from the desktop app."
                    return@setOnClickListener
                }
                positive.isEnabled = false
                status.setTextColor(color(R.color.ink_muted))
                status.text = "Pairing..."
                Thread {
                    val result = app.api.pair(serverUrl, code, name)
                    runOnUiThread {
                        val json = result.json
                        val token = json?.optString("token", "").orEmpty()
                        if (result.ok && token.isNotBlank()) {
                            app.prefs.serverUrl = serverUrl
                            app.prefs.token = token
                            app.prefs.deviceId = json?.optString("device_id", "").orEmpty()
                            app.prefs.deviceName = json?.optString("device_name", name).orEmpty().ifBlank { name }
                            app.prefs.pairedAt = json?.optString("created_at", "").orEmpty()
                            app.prefs.lastError = ""
                            app.sync.onPaired()
                            dialog.dismiss()
                            Toast.makeText(this, "Paired with desktop", Toast.LENGTH_SHORT).show()
                            app.sync.syncAsync(forced = true)
                            refresh()
                        } else {
                            positive.isEnabled = true
                            status.setTextColor(color(R.color.amber))
                            status.text = result.error.ifBlank { "Could not pair with the desktop app." }
                        }
                    }
                }.start()
            }
        }
        dialog.show()
    }

    private fun showSettingsDialog() {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(8), dp(22), 0)
        }
        val urlInput = EditText(this).apply {
            hint = "http://192.168.1.20:8765"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(app.prefs.serverUrl)
            setSingleLine(true)
        }
        val status = TextView(this).apply {
            textSize = 12.5f
            setTextColor(color(R.color.ink_muted))
            setPadding(0, dp(8), 0, dp(10))
            text = if (app.prefs.isPaired) {
                "Paired as ${app.prefs.deviceName.ifBlank { "Android phone" }}. You can change the server address without pairing again."
            } else {
                "Not paired yet."
            }
        }
        val saveButton = pillButton("Save server address", filled = true)
        val testButton = pillButton("Test connection", filled = false)
        val pairButton = pillButton("Pair new code", filled = true)
        val unpairButton = pillButton("Unpair this device", filled = false)
        saveButton.setOnClickListener {
            val cleaned = Prefs.cleanServerUrl(urlInput.text.toString())
            if (cleaned.isBlank() || cleaned == "http:") {
                status.text = "Enter a valid server URL."
                return@setOnClickListener
            }
            app.prefs.serverUrl = cleaned
            urlInput.setText(cleaned)
            status.text = "Saved. Testing connection..."
            Thread {
                val result = app.api.health(cleaned)
                runOnUiThread {
                    if (result.ok) {
                        status.setTextColor(color(R.color.emerald))
                        status.text = "Desktop answered (v${result.json?.optString("version", "?")})."
                        app.sync.syncAsync(forced = true)
                    } else {
                        status.setTextColor(color(R.color.amber))
                        status.text = result.error.ifBlank { "Desktop not reachable right now. It will retry when the desktop app is open." }
                    }
                }
            }.start()
        }
        testButton.setOnClickListener {
            val cleaned = Prefs.cleanServerUrl(urlInput.text.toString())
            if (cleaned.isBlank() || cleaned == "http:") {
                status.text = "Enter a valid server URL first."
                return@setOnClickListener
            }
            app.prefs.serverUrl = cleaned
            status.setTextColor(color(R.color.ink_muted))
            status.text = "Testing..."
            Thread {
                val health = app.api.health(cleaned)
                var authOk = false
                var detail = health.error
                if (health.ok && app.prefs.isPaired) {
                    val statusRes = app.api.status(cleaned, app.prefs.token)
                    authOk = statusRes.ok
                    if (!statusRes.ok) detail = statusRes.error
                }
                runOnUiThread {
                    if (!health.ok) {
                        status.setTextColor(color(R.color.amber))
                        status.text = detail.ifBlank { "Could not reach the desktop app." }
                    } else if (app.prefs.isPaired && !authOk) {
                        status.setTextColor(color(R.color.amber))
                        status.text = detail.ifBlank { "Desktop reachable, but the pairing was revoked. Pair a new code." }
                    } else {
                        status.setTextColor(color(R.color.emerald))
                        status.text = "Connected to desktop app v${health.json?.optString("version", "?")}."
                    }
                }
            }.start()
        }
        pairButton.setOnClickListener {
            val current = Prefs.cleanServerUrl(urlInput.text.toString())
            if (current.isNotBlank()) app.prefs.serverUrl = current
            showPairDialog(current)
        }
        unpairButton.setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle("Unpair this device?")
                .setMessage("Queued page activity on this phone will be removed and this phone will stop syncing with the desktop app.")
                .setPositiveButton("Unpair") { _, _ ->
                    prefsClearAndRefresh()
                }
                .setNegativeButton("Cancel", null)
                .show()
        }
        listOf(urlInput, saveButton, testButton, pairButton, unpairButton, status).forEach { container.addView(it) }
        AlertDialog.Builder(this)
            .setTitle("Settings")
            .setView(ScrollView(this).apply { addView(container) })
            .setNegativeButton("Close", null)
            .show()
    }

    private fun prefsClearAndRefresh() {
        app.prefs.clearPairing(keepServer = true)
        app.sync.clearLocalState()
        refresh()
    }

    private fun pillButton(label: String, filled: Boolean): Button {
        return Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 13f
            setTypeface(typeface, Typeface.BOLD)
            minHeight = 0
            minimumHeight = 0
            setPadding(dp(14), dp(9), dp(14), dp(9))
            if (filled) {
                setTextColor(Color.WHITE)
                background = rounded(color(R.color.ink), dp(12).toFloat(), 0, 0)
            } else {
                setTextColor(color(R.color.ink))
                background = rounded(color(R.color.paper), dp(12).toFloat(), dp(2), color(R.color.line))
            }
            stateListAnimator = null
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(8) }
        }
    }

    private fun filterChip(label: String): TextView {
        return TextView(this).apply {
            text = label
            textSize = 13f
            setTypeface(typeface, Typeface.BOLD)
            setPadding(dp(14), dp(7), dp(14), dp(7))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(8) }
            styleFilterChip(this, label == "All")
        }
    }

    private fun styleFilterChip(chip: TextView, selected: Boolean) {
        chip.setTextColor(if (selected) Color.WHITE else color(R.color.ink))
        chip.background = if (selected) {
            rounded(color(R.color.violet), dp(20).toFloat(), 0, 0)
        } else {
            rounded(color(R.color.paper_soft), dp(20).toFloat(), dp(1), color(R.color.line))
        }
    }

    private fun rounded(fill: Int, radiusPx: Float, strokeDp: Int, strokeColor: Int): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            setColor(fill)
            cornerRadius = radiusPx
            if (strokeDp > 0) setStroke(dp(strokeDp), strokeColor)
        }
    }

    private fun color(res: Int): Int = resources.getColor(res, theme)

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density + 0.5f).toInt()

    private fun relativeTime(at: Long): String {
        val diff = System.currentTimeMillis() - at
        return when {
            diff < 45_000 -> "just now"
            diff < 3_600_000 -> "${diff / 60_000}m ago"
            diff < 86_400_000 -> "${diff / 3_600_000}h ago"
            else -> "${diff / 86_400_000}d ago"
        }
    }

    private fun parseIso(value: String): String = value

    inner class LibraryAdapter(private val context: Context) : BaseAdapter() {
        private val items = ArrayList<JSONObject>()

        fun setItems(array: JSONArray) {
            items.clear()
            for (i in 0 until array.length()) {
                array.optJSONObject(i)?.let { items.add(it) }
            }
            notifyDataSetChanged()
        }

        fun itemAt(position: Int): JSONObject = items[position]

        override fun getCount(): Int = items.size
        override fun getItem(position: Int): Any = items[position]
        override fun getItemId(position: Int): Long = items[position].optInt("id", position).toLong()

        override fun getView(position: Int, convertView: View?, parent: ViewGroup?): View {
            val item = items[position]
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(10), dp(10), dp(10), dp(10))
                background = rounded(Color.WHITE, dp(18).toFloat(), dp(1), color(R.color.line))
                elevation = dp(1).toFloat()
                layoutParams = android.widget.AbsListView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                )
            }
            val cover = ImageView(context).apply {
                scaleType = ImageView.ScaleType.CENTER_CROP
                background = rounded(color(R.color.paper_soft), dp(10).toFloat(), dp(1), color(R.color.line))
                clipToOutline = true
                outlineProvider = object : android.view.ViewOutlineProvider() {
                    override fun getOutline(view: View, outline: android.graphics.Outline) {
                        outline.setRoundRect(0, 0, view.width, view.height, dp(10).toFloat())
                    }
                }
                layoutParams = LinearLayout.LayoutParams(dp(66), dp(94)).apply { marginEnd = dp(12) }
            }
            CoverLoader.load(cover, item.optString("cover_url", ""))

            val details = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            }
            val title = TextView(context).apply {
                text = item.optString("title", "Untitled")
                textSize = 16f
                setTypeface(typeface, Typeface.BOLD)
                setTextColor(color(R.color.ink))
                maxLines = 2
                ellipsize = android.text.TextUtils.TruncateAt.END
            }
            val type = if (item.optString("media_type") == "ANIME") "Anime" else "Manga"
            val season = item.optString("season_title", "")
            val metaBits = ArrayList<String>()
            metaBits.add(type)
            metaBits.add(item.optString("progress_label", "0"))
            if (season.isNotBlank()) metaBits.add(season)
            val sourceLabel = item.optString("source_label", "")
            val meta = TextView(context).apply {
                text = metaBits.joinToString("  •  ")
                textSize = 12.5f
                setTextColor(color(R.color.ink_muted))
                setPadding(0, dp(2), 0, dp(2))
                maxLines = 2
                ellipsize = android.text.TextUtils.TruncateAt.END
            }
            val next = TextView(context).apply {
                val prefix = if (item.optBoolean("caught_up", false)) {
                    "All caught up"
                } else if (item.optBoolean("linked", false)) {
                    "Next: " + item.optString("next_label", "")
                } else {
                    "Find on $sourceLabel"
                }
                text = prefix
                textSize = 12.5f
                setTypeface(typeface, Typeface.BOLD)
                setTextColor(if (item.optBoolean("caught_up", false)) color(R.color.emerald) else color(R.color.violet))
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }
            val status = item.optString("status", "")
            val statusLine = TextView(context).apply {
                val extra = if (item.optBoolean("user_completed", false)) "Completed" else status.replace('_', ' ').lowercase().replaceFirstChar { it.uppercase() }
                text = if (extra.isNotBlank()) extra else " "
                textSize = 11.5f
                setTextColor(color(R.color.ink_muted))
                setPadding(0, dp(2), 0, 0)
            }
            details.addView(title)
            details.addView(meta)
            details.addView(next)
            details.addView(statusLine)

            val action = Button(context).apply {
                isAllCaps = false
                textSize = 12.5f
                setTypeface(typeface, Typeface.BOLD)
                minHeight = 0
                minimumHeight = 0
                setPadding(dp(11), dp(9), dp(11), dp(9))
                setTextColor(Color.WHITE)
                background = rounded(color(R.color.ink), dp(12).toFloat(), 0, 0)
                stateListAnimator = null
                text = actionLabel(item)
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { marginStart = dp(8) }
                setOnClickListener { openEntry(item) }
            }
            row.addView(cover)
            row.addView(details)
            row.addView(action)
            return row
        }

        private fun actionLabel(item: JSONObject): String {
            val label = item.optString("next_label", "")
            val short = label.replace("Episode ", "EP ").replace("Chapter ", "Ch ")
            return when {
                !item.optBoolean("linked", false) -> "Find"
                item.optBoolean("caught_up", false) -> "Browse"
                item.optString("media_type") == "ANIME" -> "Watch\n$short"
                else -> "Read\n$short"
            }
        }
    }
}
