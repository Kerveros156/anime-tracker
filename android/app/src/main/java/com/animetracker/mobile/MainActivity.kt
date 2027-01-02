package com.animetracker.mobile

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

class MainActivity : Activity() {
    private val app: TrackerApp get() = application as TrackerApp
    private lateinit var ui: Ui

    private lateinit var listScroll: ScrollView
    private lateinit var statusScroll: ScrollView
    private lateinit var listRows: LinearLayout
    private lateinit var statusRows: LinearLayout
    private lateinit var statusSummary: LinearLayout
    private lateinit var countStamp: TextView
    private lateinit var statusCountStamp: TextView
    private lateinit var syncLine: TextView
    private lateinit var segmentsRow: LinearLayout
    private lateinit var searchField: TrackerSearchField
    private lateinit var actionRow: LinearLayout
    private lateinit var syncTopButton: ImageView
    private lateinit var navList: NavItem
    private lateinit var navStatus: NavItem

    private var page = "list"
    private var filter = "ALL"
    private var query = ""
    private var queryText = ""
    private var allEntries: JSONArray = JSONArray()
    private var lastContentSig = ""
    private var resumed = false
    private var settingsUpdateStatus: TextView? = null
    private var settingsSheet: SheetDialog? = null
    private var permissionSheet: SheetDialog? = null

    private val main = Handler(Looper.getMainLooper())
    private val busListener: () -> Unit = { refresh() }
    private val updateListener: (UpdateState) -> Unit = { next -> renderUpdateState(next) }
    private val pollRunnable = object : Runnable {
        override fun run() {
            if (app.prefs.isPaired) {
                app.sync.syncAsync()
                app.updater.checkForUpdate(manual = false)
            }
            refresh()
            main.postDelayed(this, 20000)
        }
    }

    private class NavItem(
        val container: LinearLayout,
        val indicator: View,
        val icon: ImageView,
        val label: TextView,
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (
            android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 4107)
        }
        ui = Ui(this)
        buildUi()
        showPage("list")
        refresh()
    }

    override fun onStart() {
        super.onStart()
        SyncBus.addListener(busListener)
        app.updater.addListener(updateListener)
        main.post(pollRunnable)
        refresh()
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (app.prefs.isPaired) {
            app.updater.onActivityResumed()
            app.updater.checkForUpdate(manual = false)
        }
        val current = app.updater.state
        settingsUpdateStatus?.let { tv ->
            val (text, color) = describeUpdateState(current)
            tv.text = text
            tv.setTextColor(color)
        }
        when (current) {
            is UpdateState.Ready -> if (!isFinishing && !isDestroyed) app.updater.installReady(this)
            else -> {}
        }
    }

    override fun onPause() {
        resumed = false
        super.onPause()
    }

    override fun onStop() {
        super.onStop()
        SyncBus.removeListener(busListener)
        app.updater.removeListener(updateListener)
        main.removeCallbacks(pollRunnable)
    }

    // ------------------------------------------------------------------
    // Layout
    // ------------------------------------------------------------------

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = PaperDrawable(this@MainActivity)
        }
        root.addView(buildTopBar())

        val content = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
        }

        // My List
        listScroll = ScrollView(this).apply {
            isFillViewport = false
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
            clipToPadding = false
            isVerticalScrollBarEnabled = false
            visibility = View.VISIBLE
        }
        val listContent = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.dp(16), 0, ui.dp(16), ui.dp(28))
        }
        listContent.addView(buildListHeader())
        listContent.addView(buildControlPanel())
        listContent.addView(buildSectionHeading("Rankings", "Tap a title to jump to its next episode or chapter."))
        listRows = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(12) }
        }
        listContent.addView(listRows)
        listScroll.addView(
            listContent,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT),
        )
        content.addView(
            listScroll,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT),
        )

        // Status
        statusScroll = ScrollView(this).apply {
            isFillViewport = false
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
            clipToPadding = false
            isVerticalScrollBarEnabled = false
            visibility = View.GONE
        }
        val statusContent = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.dp(16), 0, ui.dp(16), ui.dp(28))
        }
        statusContent.addView(buildStatusHeader())
        statusSummary = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(12) }
        }
        statusContent.addView(statusSummary)
        statusContent.addView(
            buildSectionHeading("In progress", "A read-only pulse of the titles you are still watching or reading."),
        )
        statusRows = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(12) }
        }
        statusContent.addView(statusRows)
        statusScroll.addView(
            statusContent,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT),
        )
        content.addView(
            statusScroll,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT),
        )
        root.addView(content)

        root.addView(View(this).apply {
            setBackgroundColor(Palette.alpha(Palette.PAPER_50, 0.14f))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ui.dp(1.5f))
        })
        root.addView(buildBottomNav())
        setContentView(root)
    }

    private fun buildTopBar(): LinearLayout {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(ui.dp(16), ui.dp(12), ui.dp(12), ui.dp(8))
        }
        bar.addView(SealView(this, 36))
        val titles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginStart = ui.dp(11)
            }
        }
        titles.addView(ui.text("Anime Tracker", 19f, ui.display, Palette.INK, -0.02f))
        titles.addView(ui.text("LOCAL LEDGER · PHONE", 8.5f, ui.monoMedium, Palette.INK_500, 0.16f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(2) }
        })
        bar.addView(titles)
        syncTopButton = ui.iconButton(
            R.drawable.ic_sync,
            "Sync now",
            tint = Palette.INK,
            kind = Ui.ButtonKind.GHOST,
            sizeDp = 36,
        ) { syncNowOrPair() }
        bar.addView(syncTopButton)
        return bar
    }

    private fun buildListHeader(): LinearLayout {
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, ui.dp(14), 0, 0)
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        col.addView(ui.horizontalRuleWithEyebrow("The ledger"))
        col.addView(ui.displayTitle("My List", 32f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(9) }
        })
        row.addView(col)
        countStamp = ui.stamp("0 titles", R.drawable.ic_list)
        row.addView(countStamp)
        wrap.addView(row)

        syncLine = ui.text("", 11f, ui.sansMedium, Palette.INK_500, null, 1.35f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(9) }
        }
        wrap.addView(syncLine)
        return wrap
    }

    private fun buildControlPanel(): LinearLayout {
        val panel = ui.panel(radiusDp = 16f, shadowDp = 4f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(14) }
        }
        segmentsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        panel.addView(segmentsRow)

        searchField = TrackerSearchField(this, ui, "Search your list…") { raw ->
            queryText = raw.trim()
            query = queryText.lowercase()
            renderListRows()
        }
        (searchField.layoutParams as LinearLayout.LayoutParams).topMargin = ui.dp(10)
        panel.addView(searchField)

        actionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(10) }
        }
        panel.addView(actionRow)
        return panel
    }

    private fun buildSectionHeading(title: String, subtitle: String): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(22) }
            addView(ui.heading(title, 20f))
            addView(ui.body(subtitle, 11.5f, Palette.INK_500).apply {
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = ui.dp(3) }
            })
        }
    }

    private fun buildStatusHeader(): LinearLayout {
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, ui.dp(14), 0, 0)
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        col.addView(ui.horizontalRuleWithEyebrow("Now showing"))
        col.addView(ui.displayTitle("Status", 32f).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(9) }
        })
        row.addView(col)
        statusCountStamp = ui.stamp("0 in progress", R.drawable.ic_activity)
        row.addView(statusCountStamp)
        wrap.addView(row)
        wrap.addView(ui.body("Only your active, unfinished titles — everything you're still watching or reading.", 12.5f, Palette.INK_600).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(10) }
        })
        return wrap
    }

    private fun buildBottomNav(): LinearLayout {
        val nav = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Palette.NIGHT)
            setPadding(ui.dp(6), 0, ui.dp(6), ui.dp(4))
        }
        navList = buildNavItem(R.drawable.ic_list, "My List") { showPage("list") }
        navStatus = buildNavItem(R.drawable.ic_activity, "Status") { showPage("status") }
        val navBrowse = buildNavItem(R.drawable.ic_globe, "Browse") {
            openBrowser("https://animepahe.pw/")
        }
        val navSettings = buildNavItem(R.drawable.ic_settings, "Settings") { showSettingsDialog() }
        nav.addView(navList.container)
        nav.addView(navStatus.container)
        nav.addView(navBrowse.container)
        nav.addView(navSettings.container)
        return nav
    }

    private fun buildNavItem(iconRes: Int, label: String, onClick: () -> Unit): NavItem {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            setPadding(0, 0, 0, ui.dp(7))
            isClickable = true
            isFocusable = true
            setOnClickListener { onClick() }
        }
        val indicator = View(this).apply {
            background = ui.box(Palette.BRAND_400, 2f, 0f)
            layoutParams = LinearLayout.LayoutParams(ui.dp(20), ui.dp(2.5f))
            alpha = 0f
        }
        val icon = ImageView(this).apply {
            setImageResource(iconRes)
            setColorFilter(Palette.INK_300)
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = LinearLayout.LayoutParams(ui.dp(20), ui.dp(20)).apply { topMargin = ui.dp(9) }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        val text = ui.text(label.uppercase(), 8.5f, ui.monoMedium, Palette.INK_300, 0.08f).apply {
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(4) }
        }
        container.addView(indicator)
        container.addView(icon)
        container.addView(text)
        container.contentDescription = label
        return NavItem(container, indicator, icon, text)
    }

    private fun updateNavItem(item: NavItem, active: Boolean) {
        item.indicator.alpha = if (active) 1f else 0f
        val color = if (active) Palette.BRAND_400 else Palette.INK_300
        item.icon.setColorFilter(color)
        item.label.setTextColor(color)
        item.label.setTypeface(if (active) ui.monoSemibold else ui.monoMedium)
    }

    private fun updateNav() {
        updateNavItem(navList, page == "list")
        updateNavItem(navStatus, page == "status")
    }

    private fun showPage(next: String) {
        page = next
        listScroll.visibility = if (next == "list") View.VISIBLE else View.GONE
        statusScroll.visibility = if (next == "status") View.VISIBLE else View.GONE
        updateNav()
        if (next == "status") renderStatus()
    }

    // ------------------------------------------------------------------
    // Data
    // ------------------------------------------------------------------

    private fun refresh() {
        val paired = app.prefs.isPaired
        val cache = app.store.libraryCache()
        allEntries = cache?.entries ?: JSONArray()

        val sig = "$paired|${allEntries.length()}|${allEntries.toString().hashCode()}"
        val dataChanged = sig != lastContentSig
        lastContentSig = sig

        countStamp.text = "${allEntries.length()} ${if (allEntries.length() == 1) "title" else "titles"}".uppercase()

        val queued = app.store.countOutbox()
        val error = app.prefs.lastError
        syncTopButton.setColorFilter(if (queued > 0 || error.isNotBlank()) Palette.BRAND_600 else Palette.INK)

        if (!paired) {
            syncLine.text = "Not paired yet — pair with your desktop to start syncing."
            syncLine.setTextColor(Palette.INK_600)
        } else {
            val parts = ArrayList<String>()
            if (cache != null && cache.updatedAt > 0) {
                parts.add("Last synced " + relativeTime(cache.updatedAt))
            } else {
                parts.add("Paired with desktop")
            }
            if (queued > 0) parts.add("$queued queued")
            if (error.isNotBlank()) parts.add(error)
            syncLine.text = parts.joinToString("  ·  ")
            syncLine.setTextColor(if (error.isNotBlank()) Palette.AMBER_DARK else Palette.INK_500)
        }

        if (dataChanged) {
            updateSegments()
            updateActionRow(paired)
            renderListRows()
            renderStatus()
        }
    }

    private fun updateActionRow(paired: Boolean) {
        actionRow.removeAllViews()
        val button = if (paired) {
            ui.button("Add title", Ui.ButtonKind.PRIMARY, R.drawable.ic_add, heightDp = 40, textSize = 12.5f) {
                showAddDialog()
            }
        } else {
            ui.button("Pair with desktop", Ui.ButtonKind.PRIMARY, R.drawable.ic_link, heightDp = 40, textSize = 12.5f) {
                showPairDialog(app.prefs.serverUrl)
            }
        }
        button.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ui.dp(42),
        )
        actionRow.addView(button)
    }

    private fun updateSegments() {
        var anime = 0
        var manga = 0
        for (i in 0 until allEntries.length()) {
            when (allEntries.optJSONObject(i)?.optString("media_type")) {
                "ANIME" -> anime++
                "MANGA" -> manga++
            }
        }
        segmentsRow.removeAllViews()
        val seg = ui.segmentedContainer()
        val tabs = listOf(
            Triple("ALL", "All", allEntries.length()),
            Triple("ANIME", "Anime", anime),
            Triple("MANGA", "Manga", manga),
        )
        tabs.forEachIndexed { index, (value, label, count) ->
            val button = ui.segmentedButton(label, count, filter == value)
            button.setOnClickListener { setFilter(value) }
            if (index < tabs.size - 1) {
                (button.layoutParams as LinearLayout.LayoutParams).marginEnd = ui.dp(2)
            }
            seg.addView(button)
        }
        segmentsRow.addView(seg)
    }

    private fun setFilter(value: String) {
        filter = value
        updateSegments()
        renderListRows()
    }

    private fun clearSearch() {
        queryText = ""
        query = ""
        searchField.edit.setText("")
    }

    private fun filteredEntries(): ArrayList<JSONObject> {
        val out = ArrayList<JSONObject>()
        for (i in 0 until allEntries.length()) {
            val item = allEntries.optJSONObject(i) ?: continue
            if (filter != "ALL" && item.optString("media_type") != filter) continue
            if (query.isNotEmpty()) {
                val haystack = (item.optString("title") + " " + item.optString("season_title")).lowercase()
                if (!haystack.contains(query)) continue
            }
            out.add(item)
        }
        return out
    }

    private fun isActiveEntry(item: JSONObject): Boolean {
        if (item.optString("status") == "FINISHED" && item.optBoolean("user_completed", false)) return false
        val progress = item.optInt("progress", 0)
        if (item.has("total_units") && !item.isNull("total_units")) {
            val total = item.optInt("total_units", 0)
            if (progress < total) return true
        }
        if (item.has("latest_aired_unit") && !item.isNull("latest_aired_unit")) {
            val latest = item.optInt("latest_aired_unit", 0)
            if (progress < latest) return true
        }
        return item.optString("status") != "FINISHED"
    }

    private fun activeEntries(): ArrayList<JSONObject> {
        val out = ArrayList<JSONObject>()
        for (i in 0 until allEntries.length()) {
            val item = allEntries.optJSONObject(i) ?: continue
            if (isActiveEntry(item)) out.add(item)
        }
        return out
    }

    private fun behindFor(item: JSONObject): Int {
        val latest = item.optInt("latest_aired_unit", 0)
        if (latest <= 0) return 0
        return maxOf(0, latest - item.optInt("progress", 0))
    }

    // ------------------------------------------------------------------
    // My List rows
    // ------------------------------------------------------------------

    private fun renderListRows() {
        listRows.removeAllViews()
        val paired = app.prefs.isPaired
        if (!paired) {
            listRows.addView(pairingEmptyPanel())
            return
        }
        if (allEntries.length() == 0) {
            listRows.addView(ui.emptyPanel(
                sealColor = Palette.BRAND_500,
                sealIconRes = R.drawable.ic_list,
                titleText = "Your ranking starts here",
                bodyText = "Add a title from the desktop app, or search AnimePahe or WeebCentral from the phone and tap Add to my list in the page overlay. Your next episode or chapter will appear here.",
                actions = listOf(
                    ui.button("Add title", Ui.ButtonKind.PRIMARY, R.drawable.ic_add, heightDp = 40, textSize = 12.5f) {
                        showAddDialog()
                    },
                    ui.button("Open browser", Ui.ButtonKind.GHOST, R.drawable.ic_globe, heightDp = 40, textSize = 12.5f) {
                        openBrowser("https://animepahe.pw/")
                    },
                ),
            ))
            return
        }
        val filtered = filteredEntries()
        if (filtered.isEmpty()) {
            listRows.addView(buildNoMatchesPanel())
            return
        }
        filtered.forEachIndexed { index, item ->
            listRows.addView(buildEntryCard(item, index + 1))
        }
    }

    private fun pairingEmptyPanel(): LinearLayout {
        return ui.emptyPanel(
            sealColor = Palette.BRAND_500,
            sealIconRes = R.drawable.ic_link,
            titleText = "Track on your phone, sync later",
            bodyText = "Pair this app with your desktop once. Pages you watch or read are saved on the phone even while the desktop app is closed, and sync automatically when it opens again.",
            actions = listOf(
                ui.button("Pair with desktop", Ui.ButtonKind.PRIMARY, R.drawable.ic_link, heightDp = 40, textSize = 12.5f) {
                    showPairDialog(app.prefs.serverUrl)
                },
                ui.button("Open browser", Ui.ButtonKind.GHOST, R.drawable.ic_globe, heightDp = 40, textSize = 12.5f) {
                    openBrowser("https://animepahe.pw/")
                },
            ),
        )
    }

    private fun buildNoMatchesPanel(): LinearLayout {
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = ui.box(
                fill = Palette.PAPER_50,
                radiusDp = 16f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.25f),
                dashed = true,
            )
            setPadding(ui.dp(18), ui.dp(28), ui.dp(18), ui.dp(28))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
        }
        val message = if (queryText.isNotEmpty()) {
            "No titles match “$queryText”" + if (filter != "ALL") " in ${filter.lowercase()} titles." else "."
        } else {
            "No ${filter.lowercase()} titles in your list yet."
        }
        panel.addView(ui.body(message, 13f, Palette.INK_700).apply {
            gravity = Gravity.CENTER
        })
        val action = if (filter != "ALL") {
            ui.button("Show all ${allEntries.length()} titles", Ui.ButtonKind.GHOST, R.drawable.ic_list, heightDp = 36, textSize = 12f) {
                clearSearch()
                setFilter("ALL")
            }
        } else {
            ui.button("Clear search", Ui.ButtonKind.GHOST, R.drawable.ic_close, heightDp = 36, textSize = 12f) {
                clearSearch()
            }
        }
        action.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ui.dp(38),
        ).apply { topMargin = ui.dp(14) }
        panel.addView(action)
        return panel
    }

    private fun buildEntryCard(item: JSONObject, rank: Int): LinearLayout {
        val mediaType = item.optString("media_type", "ANIME")
        val isAnime = mediaType != "MANGA"
        val linked = item.optBoolean("linked", false)
        val caughtUp = item.optBoolean("caught_up", false)
        val sourceLabel = item.optString("source_label", if (isAnime) "AnimePahe" else "WeebCentral")
        val accent = when {
            caughtUp -> Palette.EMERALD
            linked -> Palette.BRAND_500
            else -> Palette.INK_300
        }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = ui.pressable(
                ui.box(
                    fill = Palette.PAPER_50,
                    radiusDp = 14f,
                    strokeDp = 1.5f,
                    strokeColor = Palette.alpha(Palette.INK, 0.2f),
                    shadowDp = 3f,
                    shadowColor = Palette.alpha(Palette.INK, 0.12f),
                    accentColor = accent,
                    accentWidthDp = 4f,
                ),
                Palette.alpha(Palette.INK, 0.08f),
            )
            setPadding(ui.dp(16), ui.dp(12), ui.dp(15), ui.dp(15))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = ui.dp(10) }
            isClickable = true
            isFocusable = true
            setOnClickListener { openEntry(item) }
        }

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.TOP
        }
        val rankView = ui.text("#$rank", 18f, ui.display, Palette.INK_400, -0.02f).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            minWidth = ui.dp(24)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply {
                marginEnd = ui.dp(7)
                topMargin = ui.dp(2)
            }
        }
        top.addView(rankView)

        val coverFrame = ui.coverFrame(mediaType, 48, 68)
        (coverFrame.layoutParams as LinearLayout.LayoutParams).marginEnd = ui.dp(11)
        top.addView(coverFrame)
        CoverLoader.load(coverFrame.tag as ImageView, item.optString("cover_url", ""))

        val details = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        val title = ui.text(
            item.optString("title", "Untitled"),
            15f,
            ui.sansSemibold,
            Palette.INK,
            null,
            1.2f,
        ).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        details.addView(title)

        val chips = FlowLayout(this).apply {
            hSpacing = ui.dp(5)
            vSpacing = ui.dp(5)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(7) }
        }
        chips.addView(ui.mediaChip(mediaType))
        ui.statusChip(item.optString("status", ""))?.let { chips.addView(it) }
        chips.addView(ui.progressChip(item.optString("progress_label", "0").ifBlank { "0" }))
        val season = item.optString("season_title", "")
        if (season.isNotBlank()) {
            chips.addView(ui.chip(
                season,
                fill = Palette.BRAND_50,
                fg = Palette.BRAND_800,
                border = Palette.alpha(Palette.BRAND_600, 0.32f),
            ))
        }
        details.addView(chips)
        top.addView(details)
        card.addView(top)

        val actionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(10) }
        }
        val nextLabel = item.optString("next_label", "")
        val statusLabel = when {
            caughtUp -> "All caught up"
            linked -> "Next: $nextLabel"
            else -> "Not linked yet"
        }
        val statusTv = ui.text(
            statusLabel,
            11.5f,
            if (caughtUp || linked) ui.sansSemibold else ui.sansMedium,
            when {
                caughtUp -> Palette.EMERALD_DEEP
                linked -> Palette.INK_700
                else -> Palette.INK_500
            },
            null,
            1.2f,
        ).apply {
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            val iconRes = when {
                caughtUp -> R.drawable.ic_check
                linked -> if (isAnime) R.drawable.ic_play else R.drawable.ic_book
                else -> R.drawable.ic_link
            }
            val iconTint = when {
                caughtUp -> Palette.EMERALD
                linked -> Palette.BRAND_600
                else -> Palette.INK_400
            }
            setCompoundDrawables(ui.icon(iconRes, iconTint, 12), null, null, null)
            compoundDrawablePadding = ui.dp(5)
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = ui.dp(8)
            }
        }
        actionRow.addView(statusTv)

        val actionButton = when {
            caughtUp -> ui.button(
                "Browse site",
                Ui.ButtonKind.GHOST,
                R.drawable.ic_globe,
                heightDp = 38,
                textSize = 12f,
                horizontalPadDp = 12,
            ) { openEntry(item) }
            linked -> ui.button(
                unitActionLabel(item),
                Ui.ButtonKind.PRIMARY,
                if (isAnime) R.drawable.ic_play else R.drawable.ic_book,
                heightDp = 38,
                textSize = 12f,
                horizontalPadDp = 12,
            ) { openEntry(item) }
            else -> ui.button(
                "Find on $sourceLabel",
                Ui.ButtonKind.INK,
                R.drawable.ic_search,
                heightDp = 38,
                textSize = 12f,
                horizontalPadDp = 12,
            ) { openEntry(item) }
        }
        actionButton.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ui.dp(40),
        )
        actionRow.addView(actionButton)
        card.addView(actionRow)
        return card
    }

    // ------------------------------------------------------------------
    // Status rows
    // ------------------------------------------------------------------

    private fun renderStatus() {
        statusRows.removeAllViews()
        statusSummary.removeAllViews()
        val paired = app.prefs.isPaired
        if (!paired) {
            statusCountStamp.text = "0 IN PROGRESS"
            statusRows.addView(pairingEmptyPanel())
            return
        }
        val active = activeEntries()
        statusCountStamp.text = "${active.size} ${if (active.size == 1) "title" else "titles"} in progress".uppercase()

        val behindCount = active.count { behindFor(it) > 0 }
        val releasingCount = active.count { it.optString("status") == "RELEASING" }
        if (behindCount > 0 || releasingCount > 0) {
            val flow = FlowLayout(this).apply {
                hSpacing = ui.dp(6)
                vSpacing = ui.dp(6)
            }
            if (behindCount > 0) {
                flow.addView(ui.chip(
                    "$behindCount behind",
                    fill = Palette.blend(Palette.AMBER, Palette.PAPER_50, 0.16f),
                    fg = Palette.AMBER_DEEP,
                    border = Palette.alpha(Palette.AMBER_DARK, 0.32f),
                    iconRes = R.drawable.ic_calendar,
                ))
            }
            if (releasingCount > 0) {
                flow.addView(ui.chip(
                    "$releasingCount releasing",
                    fill = Palette.blend(Palette.SKY, Palette.PAPER_50, 0.12f),
                    fg = Palette.SKY_DARK,
                    border = Palette.alpha(Palette.SKY_DARK, 0.28f),
                    iconRes = R.drawable.ic_activity,
                ))
            }
            statusSummary.addView(flow)
        }

        if (active.isEmpty()) {
            statusRows.addView(ui.emptyPanel(
                sealColor = Palette.EMERALD,
                sealIconRes = R.drawable.ic_check,
                titleText = "Nothing in progress",
                bodyText = "Titles you are watching or reading show up here until you finish them. Add or link a title to start tracking from your phone.",
                actions = listOf(
                    ui.button("View My List", Ui.ButtonKind.GHOST, R.drawable.ic_list, heightDp = 40, textSize = 12.5f) {
                        showPage("list")
                    },
                    ui.button("Browse sites", Ui.ButtonKind.PRIMARY, R.drawable.ic_globe, heightDp = 40, textSize = 12.5f) {
                        openBrowser("https://animepahe.pw/")
                    },
                ),
            ))
            return
        }
        active.forEach { item ->
            statusRows.addView(buildStatusCard(item))
        }
    }

    private fun buildStatusCard(item: JSONObject): LinearLayout {
        val mediaType = item.optString("media_type", "ANIME")
        val isAnime = mediaType != "MANGA"
        val behind = behindFor(item)
        val completed = item.optBoolean("user_completed", false)
        val progress = item.optInt("progress", 0)
        val totalUnits = if (item.has("total_units") && !item.isNull("total_units")) {
            item.optInt("total_units", 0).takeIf { it > 0 }
        } else {
            null
        }
        val latest = item.optInt("latest_aired_unit", 0).takeIf { it > 0 }
        val totalForBar = totalUnits ?: latest
        val fraction = if (totalForBar != null && totalForBar > 0) {
            (progress.toFloat() / totalForBar.toFloat()).coerceIn(0f, 1f)
        } else {
            0f
        }
        val accent = when {
            behind > 0 -> Palette.AMBER
            completed -> Palette.EMERALD
            else -> Palette.BRAND_500
        }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = ui.pressable(
                ui.box(
                    fill = Palette.PAPER_50,
                    radiusDp = 14f,
                    strokeDp = 1.5f,
                    strokeColor = Palette.alpha(Palette.INK, 0.2f),
                    shadowDp = 3f,
                    shadowColor = Palette.alpha(Palette.INK, 0.12f),
                    accentColor = accent,
                    accentWidthDp = 4f,
                ),
                Palette.alpha(Palette.INK, 0.08f),
            )
            setPadding(ui.dp(16), ui.dp(12), ui.dp(15), ui.dp(15))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = ui.dp(10) }
            isClickable = true
            isFocusable = true
            setOnClickListener { openEntry(item) }
        }

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.TOP
        }
        val coverFrame = ui.coverFrame(mediaType, 46, 65)
        (coverFrame.layoutParams as LinearLayout.LayoutParams).marginEnd = ui.dp(11)
        top.addView(coverFrame)
        CoverLoader.load(coverFrame.tag as ImageView, item.optString("cover_url", ""))

        val details = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        details.addView(ui.cardTitle(item.optString("title", "Untitled"), 15.5f).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
        })

        val chips = FlowLayout(this).apply {
            hSpacing = ui.dp(5)
            vSpacing = ui.dp(5)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(7) }
        }
        chips.addView(ui.mediaChip(mediaType))
        ui.statusChip(item.optString("status", ""))?.let { chips.addView(it) }
        if (behind > 0) {
            val unitWord = when {
                isAnime && behind == 1 -> "episode"
                isAnime -> "episodes"
                behind == 1 -> "chapter"
                else -> "chapters"
            }
            chips.addView(ui.chip(
                "Behind by $behind $unitWord",
                fill = Palette.blend(Palette.AMBER, Palette.PAPER_50, 0.16f),
                fg = Palette.AMBER_DEEP,
                border = Palette.alpha(Palette.AMBER_DARK, 0.32f),
                iconRes = R.drawable.ic_calendar,
            ))
        }
        if (completed) {
            chips.addView(ui.chip(
                "You completed it",
                fill = Palette.blend(Palette.EMERALD, Palette.PAPER_50, 0.1f),
                fg = Palette.EMERALD_DEEP,
                border = Palette.alpha(Palette.EMERALD_DARK, 0.3f),
                iconRes = R.drawable.ic_check,
            ))
        }
        val season = item.optString("season_title", "")
        if (season.isNotBlank()) {
            chips.addView(ui.chip(
                season,
                fill = Palette.BRAND_50,
                fg = Palette.BRAND_800,
                border = Palette.alpha(Palette.BRAND_600, 0.32f),
            ))
        }
        details.addView(chips)

        val progressRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(8) }
        }
        progressRow.addView(ui.text(
            item.optString("progress_label", "0").ifBlank { "0" },
            12.5f,
            ui.sansBold,
            Palette.INK_800,
        ))
        if (totalUnits != null) {
            val unitsWord = if (isAnime) "episodes" else "chapters"
            progressRow.addView(ui.text(
                "· $totalUnits $unitsWord total",
                11.5f,
                ui.sans,
                Palette.INK_500,
            ).apply {
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { marginStart = ui.dp(6) }
            })
        }
        details.addView(progressRow)

        if (fraction > 0f) {
            val line = ProgressLineView(this).apply {
                barColor = if (behind > 0) Palette.AMBER else Palette.BRAND_500
                this.fraction = fraction
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ui.dp(6),
                ).apply { topMargin = ui.dp(8) }
            }
            details.addView(line)
        }

        val actionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(11) }
        }
        val actionButton = ui.button(
            unitActionLabel(item),
            Ui.ButtonKind.PRIMARY,
            if (isAnime) R.drawable.ic_play else R.drawable.ic_book,
            heightDp = 38,
            textSize = 12f,
            horizontalPadDp = 12,
        ) { openEntry(item) }
        actionButton.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ui.dp(40),
        )
        actionRow.addView(actionButton)
        actionRow.addView(View(this).apply {
            layoutParams = LinearLayout.LayoutParams(0, 1, 1f)
        })
        val sourceLabel = item.optString("source_label", if (isAnime) "AnimePahe" else "WeebCentral")
        actionRow.addView(ui.mono("via $sourceLabel", 9.5f, Palette.INK_400))
        details.addView(actionRow)

        top.addView(details)
        card.addView(top)
        return card
    }

    // ------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------

    private fun shortUnit(label: String): String {
        return label.replace("Episode ", "Ep ").replace("Chapter ", "Ch ").trim()
    }

    private fun unitActionLabel(item: JSONObject): String {
        val isAnime = item.optString("media_type") != "MANGA"
        val short = shortUnit(item.optString("next_label", ""))
        val verb = if (isAnime) "Watch" else "Read"
        return if (short.isBlank()) verb else "$verb $short"
    }

    private fun syncNowOrPair() {
        if (!app.prefs.isPaired) {
            showPairDialog(app.prefs.serverUrl)
            return
        }
        app.sync.syncAsync(forced = true)
        Toast.makeText(this, "Syncing with desktop...", Toast.LENGTH_SHORT).show()
        main.postDelayed({ refresh() }, 900)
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

    private fun relativeTime(at: Long): String {
        val diff = System.currentTimeMillis() - at
        return when {
            diff < 45_000 -> "just now"
            diff < 3_600_000 -> "${diff / 60_000}m ago"
            diff < 86_400_000 -> "${diff / 3_600_000}h ago"
            else -> "${diff / 86_400_000}d ago"
        }
    }

    private fun defaultDeviceName(): String {
        return android.os.Build.MODEL?.takeIf { it.isNotBlank() }?.let { "$it phone" } ?: "Android phone"
    }

    // ------------------------------------------------------------------
    // Sheets
    // ------------------------------------------------------------------

    private fun addLabeledField(sheet: SheetDialog, label: String, input: EditText, spacerAfterDp: Int = 12) {
        sheet.add(ui.fieldLabel(label))
        sheet.add(input)
        if (spacerAfterDp > 0) sheet.addSpacer(spacerAfterDp)
    }

    private fun addSheetStatus(sheet: SheetDialog): TextView {
        val tv = ui.body("", 12f, Palette.INK_500).apply { visibility = View.GONE }
        tv.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply { topMargin = ui.dp(12) }
        sheet.add(tv)
        return tv
    }

    private fun setSheetStatus(tv: TextView, message: String, color: Int) {
        tv.visibility = View.VISIBLE
        tv.setTextColor(color)
        tv.text = message
    }

    private fun stackSheetButton(sheet: SheetDialog, button: TextView, topMarginDp: Int = 8) {
        button.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ui.dp(42),
        ).apply { topMargin = ui.dp(topMarginDp) }
        sheet.add(button)
    }

    private fun showAddDialog() {
        val sheet = SheetDialog(
            this,
            ui,
            "NEW ENTRY",
            "Add a new title",
            "Search the site, open the matching series, then tap Add to my list in the Anime Tracker overlay.",
        )
        val anime = ui.optionRow(
            R.drawable.ic_play,
            "Anime",
            "Search AnimePahe and link from the series page",
        ) {
            sheet.dismiss()
            showAddSearchInput(true)
        }
        val manga = ui.optionRow(
            R.drawable.ic_book,
            "Manga",
            "Search WeebCentral and link from the series page",
            iconTint = Palette.INDIGO_DEEP,
        ) {
            sheet.dismiss()
            showAddSearchInput(false)
        }
        sheet.add(anime)
        sheet.addSpacer(8)
        sheet.add(manga)
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 38, textSize = 12f) {
            sheet.dismiss()
        }
        sheet.addActionRow(cancel)
        sheet.show()
    }

    private fun showAddSearchInput(anime: Boolean) {
        val site = if (anime) "AnimePahe" else "WeebCentral"
        val sheet = SheetDialog(
            this,
            ui,
            "SEARCH $site",
            if (anime) "Find anime" else "Find manga",
            "Search the site, open the matching series, then tap Add to my list in the Anime Tracker overlay.",
        )
        val input = ui.field(
            if (anime) "Anime title" else "Manga title",
            "",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS,
            EditorInfo.IME_ACTION_SEARCH,
        )
        addLabeledField(sheet, "Title", input, spacerAfterDp = 0)
        val status = addSheetStatus(sheet)
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
        }
        val search = ui.button("Open search", Ui.ButtonKind.PRIMARY, R.drawable.ic_search, heightDp = 40, textSize = 12.5f) {}
        search.setOnClickListener {
            val q = input.text.toString().trim()
            if (q.isBlank()) {
                setSheetStatus(status, "Type a title to search for.", Palette.AMBER_DARK)
                return@setOnClickListener
            }
            val encoded = Uri.encode(q)
            val url = if (anime) {
                "https://animepahe.pw/?at_query=$encoded"
            } else {
                "https://weebcentral.com/search?text=$encoded"
            }
            sheet.dismiss()
            openBrowser(url)
        }
        sheet.addActionRow(cancel, search)
        sheet.show()
    }

    private fun showPairDialog(prefillUrl: String) {
        val sheet = SheetDialog(
            this,
            ui,
            "CONNECT PHONE",
            "Pair with desktop",
            "In the desktop app open Settings -> Phone tracking, turn it on, then Generate pairing code. Use the http:// address shown there (same Wi-Fi or Tailscale).",
        )
        val urlInput = ui.field(
            "http://192.168.1.20:8765",
            prefillUrl.ifBlank { "http://" },
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI,
            EditorInfo.IME_ACTION_NEXT,
        )
        val codeInput = ui.field(
            "6-digit pairing code",
            "",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS,
            EditorInfo.IME_ACTION_NEXT,
        )
        val nameInput = ui.field(
            "Device name",
            defaultDeviceName(),
            InputType.TYPE_CLASS_TEXT,
            EditorInfo.IME_ACTION_DONE,
        )
        addLabeledField(sheet, "Desktop server URL", urlInput)
        addLabeledField(sheet, "Pairing code", codeInput)
        addLabeledField(sheet, "Device name", nameInput, spacerAfterDp = 0)
        val status = addSheetStatus(sheet)
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
        }
        val pair = ui.button("Pair", Ui.ButtonKind.PRIMARY, R.drawable.ic_link, heightDp = 40, textSize = 12.5f) {}
        pair.setOnClickListener {
            val serverUrl = Prefs.cleanServerUrl(urlInput.text.toString())
            val code = codeInput.text.toString().trim()
            val name = nameInput.text.toString().trim().ifBlank { "Android phone" }
            if (serverUrl.isBlank() || serverUrl == "http:") {
                setSheetStatus(status, "Enter the desktop server URL first.", Palette.AMBER_DARK)
                return@setOnClickListener
            }
            if (code.isBlank()) {
                setSheetStatus(status, "Enter the pairing code from the desktop app.", Palette.AMBER_DARK)
                return@setOnClickListener
            }
            pair.isEnabled = false
            pair.alpha = 0.55f
            setSheetStatus(status, "Pairing...", Palette.INK_500)
            Thread {
                val result = app.api.pair(serverUrl, code, name)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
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
                        sheet.dismiss()
                        Toast.makeText(this, "Paired with desktop", Toast.LENGTH_SHORT).show()
                        app.sync.syncAsync(forced = true)
                        app.updater.checkForUpdate(manual = false)
                        refresh()
                    } else {
                        pair.isEnabled = true
                        pair.alpha = 1f
                        setSheetStatus(
                            status,
                            result.error.ifBlank { "Could not pair with the desktop app." },
                            Palette.AMBER_DARK,
                        )
                    }
                }
            }.start()
        }
        sheet.addActionRow(cancel, pair)
        sheet.show()
    }

    private fun describeUpdateState(state: UpdateState): Pair<String, Int> {
        return when (state) {
            is UpdateState.Idle -> "Updates come from your desktop app over the same connection." to Palette.INK_500
            is UpdateState.Checking -> "Checking the desktop for a newer build…" to Palette.INK_500
            is UpdateState.UpToDate -> "You're running the latest build." to Palette.EMERALD_DEEP
            is UpdateState.NeedsPermission -> "Version ${state.info.versionName} is ready — allow installs from Anime Tracker in Android settings." to Palette.AMBER_DARK
            is UpdateState.Downloading -> {
                val pct = if (state.total > 0) ((state.bytes * 100) / state.total).coerceIn(0, 100) else 0
                val mb = state.bytes / (1024.0 * 1024.0)
                val totalMb = state.total / (1024.0 * 1024.0)
                val progress = if (state.total > 0) {
                    String.format(Locale.US, "%.0f / %.0f MB", mb, totalMb)
                } else {
                    String.format(Locale.US, "%.0f MB", mb)
                }
                "Downloading ${state.info.versionName} — $pct% ($progress)" to Palette.INK_700
            }
            is UpdateState.Ready -> "Update downloaded — opening Android's installer…" to Palette.INK_700
            is UpdateState.Installing -> "Confirm the update in Android's installer…" to Palette.INK_700
            is UpdateState.Failed -> state.message to Palette.AMBER_DARK
        }
    }

    private fun renderUpdateState(next: UpdateState) {
        settingsUpdateStatus?.let { tv ->
            val (text, color) = describeUpdateState(next)
            tv.text = text
            tv.setTextColor(color)
        }
        if (isFinishing || isDestroyed) return
        when (next) {
            is UpdateState.NeedsPermission -> showInstallPermissionSheet(next.info)
            is UpdateState.Ready -> if (resumed) app.updater.installReady(this)
            else -> {}
        }
    }

    private fun showInstallPermissionSheet(info: UpdateInfo) {
        if (permissionSheet?.dialog?.isShowing == true) return
        val sheet = SheetDialog(
            this,
            ui,
            "APP UPDATE",
            "Allow app updates",
            "Anime Tracker ${info.versionName} is ready. Android asks once for permission to install updates from this app; after that, new builds install with one confirmation.",
        )
        val later = ui.button("Later", Ui.ButtonKind.GHOST, heightDp = 40, textSize = 12.5f) {
            app.updater.ignoreCurrentForAuto()
            sheet.dismiss()
        }
        val open = ui.button("Open settings", Ui.ButtonKind.PRIMARY, R.drawable.ic_settings, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
            try {
                app.updater.notePermissionSettingsOpened()
                startActivity(app.updater.installPermissionIntent())
            } catch (_: Exception) {
                Toast.makeText(this, "Could not open Android settings.", Toast.LENGTH_SHORT).show()
            }
        }
        sheet.addActionRow(later, open)
        sheet.dialog.setOnCancelListener {
            app.updater.ignoreCurrentForAuto()
        }
        sheet.dialog.setOnDismissListener {
            if (permissionSheet === sheet) permissionSheet = null
        }
        permissionSheet = sheet
        sheet.show()
    }

    private fun showSettingsDialog() {
        val paired = app.prefs.isPaired
        val sheet = SheetDialog(
            this,
            ui,
            "DEVICE",
            "Settings",
            if (paired) {
                "Paired as ${app.prefs.deviceName.ifBlank { "Android phone" }}. You can change the server address without pairing again."
            } else {
                "Not paired yet. Pair this phone with a one-time code from the desktop app."
            },
        )
        settingsSheet = sheet
        sheet.dialog.setOnDismissListener {
            settingsUpdateStatus = null
            if (settingsSheet === sheet) settingsSheet = null
        }
        val urlInput = ui.field(
            "http://192.168.1.20:8765",
            app.prefs.serverUrl,
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI,
            EditorInfo.IME_ACTION_DONE,
        )
        addLabeledField(sheet, "Desktop server URL", urlInput, spacerAfterDp = 0)
        val status = addSheetStatus(sheet)
        if (paired) {
            setSheetStatus(
                status,
                "Device token stored on this phone. Queued page activity syncs when the desktop app opens.",
                Palette.INK_500,
            )
        } else {
            setSheetStatus(status, "No device token on this phone yet.", Palette.INK_500)
        }

        val save = ui.button("Save server address", Ui.ButtonKind.PRIMARY, R.drawable.ic_check, heightDp = 40, textSize = 12.5f) {}
        save.setOnClickListener {
            val cleaned = Prefs.cleanServerUrl(urlInput.text.toString())
            if (cleaned.isBlank() || cleaned == "http:") {
                setSheetStatus(status, "Enter a valid server URL.", Palette.AMBER_DARK)
                return@setOnClickListener
            }
            app.prefs.serverUrl = cleaned
            urlInput.setText(cleaned)
            setSheetStatus(status, "Saved. Testing connection...", Palette.INK_500)
            save.isEnabled = false
            save.alpha = 0.55f
            Thread {
                val result = app.api.health(cleaned)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    save.isEnabled = true
                    save.alpha = 1f
                    if (result.ok) {
                        setSheetStatus(
                            status,
                            "Desktop answered (v${result.json?.optString("version", "?")}).",
                            Palette.EMERALD_DEEP,
                        )
                        app.sync.syncAsync(forced = true)
                        refresh()
                    } else {
                        setSheetStatus(
                            status,
                            result.error.ifBlank { "Desktop not reachable right now. It will retry when the desktop app is open." },
                            Palette.AMBER_DARK,
                        )
                    }
                }
            }.start()
        }

        val test = ui.button("Test connection", Ui.ButtonKind.GHOST, R.drawable.ic_link, heightDp = 40, textSize = 12.5f) {}
        test.setOnClickListener {
            val cleaned = Prefs.cleanServerUrl(urlInput.text.toString())
            if (cleaned.isBlank() || cleaned == "http:") {
                setSheetStatus(status, "Enter a valid server URL first.", Palette.AMBER_DARK)
                return@setOnClickListener
            }
            app.prefs.serverUrl = cleaned
            setSheetStatus(status, "Testing...", Palette.INK_500)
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
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    when {
                        !health.ok -> setSheetStatus(
                            status,
                            detail.ifBlank { "Could not reach the desktop app." },
                            Palette.AMBER_DARK,
                        )
                        app.prefs.isPaired && !authOk -> setSheetStatus(
                            status,
                            detail.ifBlank { "Desktop reachable, but the pairing was revoked. Pair a new code." },
                            Palette.AMBER_DARK,
                        )
                        else -> setSheetStatus(
                            status,
                            "Connected to desktop app v${health.json?.optString("version", "?")}.",
                            Palette.EMERALD_DEEP,
                        )
                    }
                }
            }.start()
        }

        val pair = ui.button("Pair new code", Ui.ButtonKind.SOFT, R.drawable.ic_link, heightDp = 40, textSize = 12.5f) {
            val current = Prefs.cleanServerUrl(urlInput.text.toString())
            if (current.isNotBlank()) app.prefs.serverUrl = current
            sheet.dismiss()
            showPairDialog(current)
        }

        val unpair = ui.button("Unpair this device", Ui.ButtonKind.GHOST_DANGER, R.drawable.ic_close, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
            showUnpairConfirm()
        }

        stackSheetButton(sheet, save, 14)
        stackSheetButton(sheet, test, 8)
        stackSheetButton(sheet, pair, 8)
        stackSheetButton(sheet, unpair, 8)

        sheet.addSpacer(18)
        sheet.add(ui.horizontalRuleWithEyebrow("App update"))
        sheet.add(ui.mono(
            "INSTALLED BUILD ${app.updater.currentVersionName().ifBlank { "?" }}",
            9.5f,
            Palette.INK_400,
        ).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(8) }
        })
        val updateStatus = ui.body("", 12f, Palette.INK_500).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = ui.dp(5) }
        }
        val (initialText, initialColor) = describeUpdateState(app.updater.state)
        updateStatus.text = initialText
        updateStatus.setTextColor(initialColor)
        sheet.add(updateStatus)
        settingsUpdateStatus = updateStatus
        val checkUpdate = ui.button(
            "Check for updates",
            Ui.ButtonKind.SOFT,
            R.drawable.ic_refresh,
            heightDp = 40,
            textSize = 12.5f,
        ) {
            app.updater.checkForUpdate(manual = true)
        }
        stackSheetButton(sheet, checkUpdate, 8)

        val close = ui.button("Close", Ui.ButtonKind.GHOST, heightDp = 38, textSize = 12f) {
            sheet.dismiss()
        }
        sheet.addActionRow(close)
        sheet.show()
    }

    private fun showUnpairConfirm() {
        val sheet = SheetDialog(
            this,
            ui,
            "DANGER ZONE",
            "Unpair this device?",
            "Queued page activity on this phone will be removed and this phone will stop syncing with the desktop app.",
        )
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
        }
        val unpair = ui.button("Unpair", Ui.ButtonKind.DANGER, R.drawable.ic_close, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
            app.prefs.clearPairing(keepServer = true)
            app.sync.clearLocalState()
            app.updater.reset()
            refresh()
        }
        sheet.addActionRow(cancel, unpair)
        sheet.show()
    }
}
