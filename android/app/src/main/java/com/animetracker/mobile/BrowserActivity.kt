package com.animetracker.mobile

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import org.mozilla.geckoview.AllowOrDeny
import org.mozilla.geckoview.GeckoResult
import org.mozilla.geckoview.GeckoSession
import org.mozilla.geckoview.GeckoSessionSettings
import org.mozilla.geckoview.GeckoView

class BrowserActivity : Activity() {
    private data class Tab(
        val id: Int,
        val session: GeckoSession,
        var url: String = "",
        var title: String = "",
        var canGoBack: Boolean = false,
        var canGoForward: Boolean = false,
    )

    private val app: TrackerApp get() = application as TrackerApp
    private val main = Handler(Looper.getMainLooper())
    private val tabs = ArrayList<Tab>()
    private var activeIndex = -1
    private var nextTabId = 1
    private var fullscreen = false
    private var initialUrl = "https://animepahe.pw/"
    private var initialOpened = false

    private lateinit var ui: Ui
    private lateinit var chrome: LinearLayout
    private lateinit var toolbar: LinearLayout
    private lateinit var geckoView: GeckoView
    private lateinit var pageNotice: TextView
    private lateinit var titleText: TextView
    private lateinit var tabsButton: TextView
    private lateinit var backButton: android.widget.ImageView
    private lateinit var progressBar: ProgressBar

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        ui = Ui(this)
        initialUrl = intent.getStringExtra("url")?.takeIf { it.startsWith("http://") || it.startsWith("https://") }
            ?: initialUrl
        buildUi()
        // The built-in page-tracking extension must be registered before the
        // first site page loads so the content script is injected immediately.
        app.bridge.whenReady { loadInitialOnce() }
        main.postDelayed({ loadInitialOnce() }, 5000)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val url = intent.getStringExtra("url")?.takeIf {
            it.startsWith("http://") || it.startsWith("https://")
        } ?: return
        // This activity is singleTask so home actions reuse the existing
        // browser instance; open the new target instead of ignoring the intent.
        if (!initialOpened || tabs.isEmpty()) {
            initialUrl = url
            if (app.bridge.ready) loadInitialOnce()
        } else {
            openNewTab(url)
        }
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
        }
        chrome = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Palette.PAPER_50)
        }
        toolbar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(ui.dp(8), ui.dp(7), ui.dp(8), ui.dp(7))
        }
        backButton = ui.iconButton(
            R.drawable.ic_arrow_back,
            "Back",
            tint = Palette.INK,
            kind = Ui.ButtonKind.GHOST,
            sizeDp = 34,
        ) { handleBack() }
        addToolbarButton(backButton)
        val reload = ui.iconButton(
            R.drawable.ic_refresh,
            "Reload",
            tint = Palette.INK,
            kind = Ui.ButtonKind.GHOST,
            sizeDp = 34,
        ) { activeTab()?.session?.reload() }
        addToolbarButton(reload)

        titleText = ui.text("Loading…", 12.5f, ui.sansSemibold, Palette.INK, null, 1.15f).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginStart = ui.dp(4)
                marginEnd = ui.dp(6)
            }
        }
        toolbar.addView(titleText)

        tabsButton = ui.button(
            "1",
            Ui.ButtonKind.GHOST,
            R.drawable.ic_tabs,
            heightDp = 34,
            textSize = 11f,
            horizontalPadDp = 9,
        ) { showTabsDialog() }.apply {
            contentDescription = "Tabs"
        }
        (tabsButton.layoutParams as LinearLayout.LayoutParams).marginEnd = ui.dp(5)
        toolbar.addView(tabsButton)

        val newTab = ui.iconButton(
            R.drawable.ic_add,
            "New tab",
            tint = Palette.INK,
            kind = Ui.ButtonKind.GHOST,
            sizeDp = 34,
        ) { showNewTabDialog() }
        toolbar.addView(newTab)
        chrome.addView(toolbar)

        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = false
            max = 100
            progressTintList = ColorStateList.valueOf(Palette.BRAND_500)
            progressBackgroundTintList = ColorStateList.valueOf(Palette.PAPER_200)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ui.dp(3))
            visibility = View.GONE
        }
        chrome.addView(progressBar)
        chrome.addView(View(this).apply {
            setBackgroundColor(Palette.alpha(Palette.INK, 0.18f))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ui.dp(1.5f))
        })
        root.addView(chrome)

        val browserFrame = FrameLayout(this)
        geckoView = GeckoView(this)
        // Keep GeckoView's default SurfaceView backend: the TextureView backend
        // can stay black on some Android devices/GPUs.  The notice sits above
        // the page so startup/network failures are visible instead of an
        // unexplained black area.
        browserFrame.addView(
            geckoView,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT),
        )
        pageNotice = TextView(this).apply {
            text = "Starting browser…"
            textSize = 12.5f
            setTypeface(ui.sansMedium)
            setTextColor(Palette.INK)
            gravity = Gravity.CENTER
            maxLines = 5
            ellipsize = android.text.TextUtils.TruncateAt.END
            setLineSpacing(0f, 1.3f)
            background = ui.box(
                fill = Palette.PAPER_50,
                radiusDp = 14f,
                strokeDp = 1.5f,
                strokeColor = Palette.alpha(Palette.INK, 0.25f),
                shadowDp = 3f,
                shadowColor = Palette.alpha(Palette.INK, 0.25f),
            )
            setPadding(ui.dp(16), ui.dp(12), ui.dp(19), ui.dp(15))
        }
        browserFrame.addView(
            pageNotice,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL,
            ).apply { setMargins(ui.dp(16), ui.dp(16), ui.dp(16), 0) },
        )
        root.addView(
            browserFrame,
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f),
        )
        setContentView(root)
    }

    private fun addToolbarButton(view: View) {
        val lp = view.layoutParams
        if (lp is LinearLayout.LayoutParams) {
            lp.marginEnd = ui.dp(5)
        } else {
            view.layoutParams = LinearLayout.LayoutParams(
                ui.dp(36),
                ui.dp(36),
            ).apply { marginEnd = ui.dp(5) }
        }
        toolbar.addView(view)
    }

    private fun loadInitialOnce() {
        if (initialOpened || isFinishing || isDestroyed) return
        initialOpened = true
        openNewTab(initialUrl)
    }

    private fun activeTab(): Tab? = tabs.getOrNull(activeIndex)

    private fun createTabObject(url: String): Tab {
        val settings = GeckoSessionSettings.Builder()
            .usePrivateMode(false)
            .build()
        val session = GeckoSession(settings)
        session.open(app.runtime)
        val tab = Tab(nextTabId++, session, url)
        attachDelegates(tab)
        tabs.add(tab)
        return tab
    }

    private fun showPageNotice(text: String) {
        pageNotice.text = text
        pageNotice.visibility = View.VISIBLE
    }

    private fun hidePageNotice() {
        pageNotice.visibility = View.GONE
    }

    private fun setLoading(active: Boolean) {
        progressBar.visibility = if (active) View.VISIBLE else View.GONE
        if (active) progressBar.progress = 18 else progressBar.progress = 0
    }

    private fun openNewTab(url: String) {
        if (fullscreen) setFullscreen(false)
        val tab = createTabObject(url)
        activateTab(tabs.indexOf(tab))
        showPageNotice("Loading page…\n$url")
        setLoading(true)
        tab.session.loadUri(url)
    }

    private fun activateTab(index: Int) {
        if (index !in tabs.indices) return
        val tab = tabs[index]
        try {
            geckoView.releaseSession()
        } catch (_: Exception) {
        }
        activeIndex = index
        geckoView.setSession(tab.session)
        hidePageNotice()
        setLoading(false)
        updateToolbar()
    }

    private fun closeCurrentTab() {
        val tab = activeTab() ?: return
        if (tabs.size <= 1) {
            finish()
            return
        }
        tabs.removeAt(activeIndex)
        try {
            tab.session.close()
        } catch (_: Exception) {
        }
        val nextIndex = activeIndex.coerceAtMost(tabs.size - 1)
        activeIndex = -1
        activateTab(nextIndex)
    }

    private fun attachDelegates(tab: Tab) {
        tab.session.contentDelegate = object : GeckoSession.ContentDelegate {
            override fun onTitleChange(session: GeckoSession, title: String?) {
                tab.title = title.orEmpty()
                if (activeTab() === tab) updateToolbar()
            }

            override fun onFullScreen(session: GeckoSession, fullScreen: Boolean) {
                setFullscreen(fullScreen)
            }

            override fun onCrash(session: GeckoSession) {
                Toast.makeText(this@BrowserActivity, "Page renderer crashed. Reloading...", Toast.LENGTH_SHORT).show()
                showPageNotice("Page renderer crashed. Reloading...")
                tab.session.reload()
            }

            override fun onFirstContentfulPaint(session: GeckoSession) {
                if (activeTab() === tab) {
                    hidePageNotice()
                    setLoading(false)
                }
            }
        }
        tab.session.navigationDelegate = object : GeckoSession.NavigationDelegate {
            override fun onLocationChange(
                session: GeckoSession,
                url: String?,
                permissions: MutableList<GeckoSession.PermissionDelegate.ContentPermission>,
                hasUserGesture: Boolean,
            ) {
                tab.url = url.orEmpty()
                if (activeTab() === tab) updateToolbar()
            }

            override fun onCanGoBack(session: GeckoSession, canGoBack: Boolean) {
                tab.canGoBack = canGoBack
                if (activeTab() === tab) updateToolbar()
            }

            override fun onCanGoForward(session: GeckoSession, canGoForward: Boolean) {
                tab.canGoForward = canGoForward
            }

            override fun onLoadRequest(
                session: GeckoSession,
                request: GeckoSession.NavigationDelegate.LoadRequest,
            ): GeckoResult<AllowOrDeny> {
                val uri = request.uri.lowercase()
                return if (uri.startsWith("http://") || uri.startsWith("https://") || uri.startsWith("about:")) {
                    GeckoResult.fromValue(AllowOrDeny.ALLOW)
                } else {
                    GeckoResult.fromValue(AllowOrDeny.DENY)
                }
            }

            override fun onLoadError(
                session: GeckoSession,
                uri: String?,
                error: org.mozilla.geckoview.WebRequestError,
            ): GeckoResult<String>? {
                if (activeTab() === tab) {
                    setLoading(false)
                    val detail = when (error.category) {
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_SECURITY -> "security error"
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_NETWORK -> "network error"
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_CONTENT -> "content error"
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_URI -> "invalid address"
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_PROXY -> "proxy error"
                        org.mozilla.geckoview.WebRequestError.ERROR_CATEGORY_SAFEBROWSING -> "blocked by safe browsing"
                        else -> "unknown error"
                    }
                    showPageNotice("Could not load page ($detail).\n${uri ?: tab.url}\nUse Reload to try again.")
                }
                return null
            }

            override fun onNewSession(session: GeckoSession, uri: String): GeckoResult<GeckoSession>? {
                val target = uri
                if (!target.startsWith("http://") && !target.startsWith("https://")) {
                    return GeckoResult.fromValue(null)
                }
                val newTab = createTabObject(target)
                // GeckoView loads the target URI into the returned session;
                // make it the visible tab so target=_blank/window.open works.
                activateTab(tabs.indexOf(newTab))
                Toast.makeText(this@BrowserActivity, "Opened new tab", Toast.LENGTH_SHORT).show()
                return GeckoResult.fromValue(newTab.session)
            }
        }
        tab.session.permissionDelegate = object : GeckoSession.PermissionDelegate {
            override fun onContentPermissionRequest(
                session: GeckoSession,
                perm: GeckoSession.PermissionDelegate.ContentPermission,
            ): GeckoResult<Int> {
                return when (perm.permission) {
                    GeckoSession.PermissionDelegate.PERMISSION_AUTOPLAY_AUDIBLE,
                    GeckoSession.PermissionDelegate.PERMISSION_AUTOPLAY_INAUDIBLE,
                    GeckoSession.PermissionDelegate.PERMISSION_PERSISTENT_STORAGE ->
                        GeckoResult.fromValue(GeckoSession.PermissionDelegate.ContentPermission.VALUE_ALLOW)
                    else ->
                        GeckoResult.fromValue(GeckoSession.PermissionDelegate.ContentPermission.VALUE_DENY)
                }
            }
        }
        tab.session.progressDelegate = object : GeckoSession.ProgressDelegate {
            override fun onPageStart(session: GeckoSession, url: String) {
                if (activeTab() === tab) {
                    showPageNotice("Loading page…\n$url")
                    setLoading(true)
                    updateToolbar()
                }
            }

            override fun onPageStop(session: GeckoSession, success: Boolean) {
                if (activeTab() === tab) {
                    setLoading(false)
                    if (success) {
                        hidePageNotice()
                    } else if (pageNotice.text.startsWith("Loading")) {
                        showPageNotice("Page did not finish loading.\nUse Reload to try again.")
                    }
                    updateToolbar()
                }
            }
        }
    }

    private fun updateToolbar() {
        val tab = activeTab() ?: return
        val label = tab.title.ifBlank { tab.url.ifBlank { "New tab" } }
        titleText.text = label
        backButton.isEnabled = tab.canGoBack
        backButton.alpha = if (tab.canGoBack) 1f else 0.4f
        tabsButton.text = tabs.size.toString()
    }

    private fun showTabsDialog() {
        val sheet = SheetDialog(
            this,
            ui,
            "BROWSER",
            "Tabs",
            "${tabs.size} open ${if (tabs.size == 1) "tab" else "tabs"}",
        )
        tabs.forEachIndexed { index, tab ->
            val row = ui.optionRow(
                R.drawable.ic_globe,
                tab.title.ifBlank { tab.url.ifBlank { "New tab" } },
                tab.url,
                active = index == activeIndex,
                iconTint = if (index == activeIndex) Palette.BRAND_700 else Palette.INK_500,
            ) {
                sheet.dismiss()
                activateTab(index)
            }
            sheet.add(row)
            if (index < tabs.size - 1) sheet.addSpacer(6)
        }
        val close = ui.button("Close current", Ui.ButtonKind.GHOST_DANGER, R.drawable.ic_close, heightDp = 40, textSize = 12f) {
            sheet.dismiss()
            if (tabs.size > 1) closeCurrentTab() else finish()
        }
        val newTab = ui.button("New tab", Ui.ButtonKind.PRIMARY, R.drawable.ic_add, heightDp = 40, textSize = 12f) {
            sheet.dismiss()
            showNewTabDialog()
        }
        sheet.addActionRow(close, newTab)
        sheet.show()
    }

    private fun showNewTabDialog() {
        val sheet = SheetDialog(this, ui, "BROWSER", "Open in new tab", "Pick a tracked site or type an address.")
        val anime = ui.optionRow(R.drawable.ic_play, "AnimePahe", "animepahe.pw") {
            sheet.dismiss()
            openNewTab("https://animepahe.pw/")
        }
        val manga = ui.optionRow(R.drawable.ic_book, "WeebCentral", "weebcentral.com", iconTint = Palette.INDIGO_DEEP) {
            sheet.dismiss()
            openNewTab("https://weebcentral.com/")
        }
        val address = ui.optionRow(R.drawable.ic_globe, "Enter address", "Open any http(s) link", iconTint = Palette.INK_600) {
            sheet.dismiss()
            showAddressDialog()
        }
        sheet.add(anime)
        sheet.addSpacer(8)
        sheet.add(manga)
        sheet.addSpacer(8)
        sheet.add(address)
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 38, textSize = 12f) {
            sheet.dismiss()
        }
        sheet.addActionRow(cancel)
        sheet.show()
    }

    private fun showAddressDialog() {
        val sheet = SheetDialog(this, ui, "BROWSER", "Enter address", "Type a full http(s) URL or a domain name.")
        val input = ui.field(
            "https://...",
            "",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI,
            EditorInfo.IME_ACTION_GO,
        )
        sheet.add(ui.fieldLabel("Address"))
        sheet.add(input)
        val status = ui.body("", 12f, Palette.AMBER_DARK).apply { visibility = View.GONE }
        status.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        ).apply { topMargin = ui.dp(10) }
        sheet.add(status)
        val cancel = ui.button("Cancel", Ui.ButtonKind.GHOST, heightDp = 40, textSize = 12.5f) {
            sheet.dismiss()
        }
        val open = ui.button("Open", Ui.ButtonKind.PRIMARY, R.drawable.ic_arrow_forward, heightDp = 40, textSize = 12.5f) {}
        open.setOnClickListener {
            var url = input.text.toString().trim()
            if (url.isBlank()) {
                status.visibility = View.VISIBLE
                status.text = "Enter an address first."
                return@setOnClickListener
            }
            if (!url.startsWith("http://") && !url.startsWith("https://")) {
                url = "https://$url"
            }
            sheet.dismiss()
            openNewTab(url)
        }
        sheet.addActionRow(cancel, open)
        sheet.show()
    }

    private fun handleBack() {
        if (fullscreen) {
            setFullscreen(false)
            return
        }
        val tab = activeTab()
        if (tab != null && tab.canGoBack) {
            tab.session.goBack()
        } else {
            finish()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        handleBack()
    }

    @SuppressLint("InlinedApi")
    private fun setFullscreen(full: Boolean) {
        fullscreen = full
        chrome.visibility = if (full) View.GONE else View.VISIBLE
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = if (full) {
            (View.SYSTEM_UI_FLAG_FULLSCREEN or
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
        } else {
            View.SYSTEM_UI_FLAG_VISIBLE
        }
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        for (tab in tabs) {
            try {
                tab.session.close()
            } catch (_: Exception) {
            }
        }
        tabs.clear()
        try {
            geckoView.releaseSession()
        } catch (_: Exception) {
        }
        super.onDestroy()
    }
}
