package com.animetracker.mobile

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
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

    private lateinit var toolbar: LinearLayout
    private lateinit var geckoView: GeckoView
    private lateinit var pageNotice: TextView
    private lateinit var titleText: TextView
    private lateinit var tabsButton: Button
    private lateinit var backButton: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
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
        toolbar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#172018"))
            setPadding(dp(6), dp(5), dp(6), dp(5))
        }
        backButton = toolButton("‹")
        backButton.textSize = 24f
        backButton.setOnClickListener { handleBack() }
        val reload = toolButton("↻")
        reload.setOnClickListener { activeTab()?.session?.reload() }
        titleText = TextView(this).apply {
            text = "Loading..."
            textSize = 12.5f
            setTextColor(Color.WHITE)
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(dp(6), 0, dp(6), 0)
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        tabsButton = toolButton("Tabs 1")
        tabsButton.setOnClickListener { showTabsDialog() }
        val newTab = toolButton("+")
        newTab.textSize = 21f
        newTab.setOnClickListener { showNewTabDialog() }
        val home = toolButton("⌂")
        home.setOnClickListener { finish() }
        toolbar.addView(backButton)
        toolbar.addView(reload)
        toolbar.addView(titleText)
        toolbar.addView(tabsButton)
        toolbar.addView(newTab)
        toolbar.addView(home)
        root.addView(toolbar)

        val browserFrame = FrameLayout(this)
        geckoView = GeckoView(this)
        // Keep GeckoView's default SurfaceView backend: the TextureView backend
        // can stay black on some Android devices/GPUs.  The notice sits above
        // the page so startup/network failures are visible instead of an
        // unexplained black area.
        browserFrame.addView(
            geckoView,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        )
        pageNotice = TextView(this).apply {
            text = "Starting browser..."
            textSize = 13f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            setPadding(dp(16), dp(12), dp(16), dp(12))
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                setColor(0xB3000000.toInt())
                cornerRadius = dp(12).toFloat()
            }
        }
        browserFrame.addView(
            pageNotice,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL
            ).apply { setMargins(dp(16), dp(16), dp(16), 0) }
        )
        root.addView(
            browserFrame,
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
        )
        setContentView(root)
    }

    private fun toolButton(label: String): Button {
        return Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 13f
            setTypeface(typeface, Typeface.BOLD)
            setTextColor(Color.WHITE)
            minWidth = 0
            minimumWidth = dp(38)
            minHeight = 0
            minimumHeight = 0
            setPadding(dp(9), dp(8), dp(9), dp(8))
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                setColor(Color.parseColor("#2A352B"))
                cornerRadius = dp(10).toFloat()
            }
            stateListAnimator = null
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(5) }
        }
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

    private fun openNewTab(url: String) {
        if (fullscreen) setFullscreen(false)
        val tab = createTabObject(url)
        activateTab(tabs.indexOf(tab))
        showPageNotice("Loading...\n$url")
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
                if (activeTab() === tab) hidePageNotice()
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
                    showPageNotice("Loading...\n$url")
                    updateToolbar()
                }
            }

            override fun onPageStop(session: GeckoSession, success: Boolean) {
                if (activeTab() === tab) {
                    if (success) hidePageNotice() else if (pageNotice.text.startsWith("Loading")) {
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
        backButton.alpha = if (tab.canGoBack) 1f else 0.45f
        tabsButton.text = "Tabs ${tabs.size}"
    }

    private fun showTabsDialog() {
        val labels = tabs.mapIndexed { index, tab ->
            val prefix = if (index == activeIndex) "● " else "○ "
            prefix + (tab.title.ifBlank { tab.url.ifBlank { "New tab" } })
        }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Tabs")
            .setItems(labels) { _, which -> activateTab(which) }
            .setPositiveButton("New tab") { _, _ -> showNewTabDialog() }
            .setNeutralButton("Close current") { _, _ ->
                if (tabs.size > 1) closeCurrentTab() else finish()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showNewTabDialog() {
        AlertDialog.Builder(this)
            .setTitle("Open in new tab")
            .setItems(arrayOf("AnimePahe", "WeebCentral", "Enter address")) { _, which ->
                when (which) {
                    0 -> openNewTab("https://animepahe.pw/")
                    1 -> openNewTab("https://weebcentral.com/")
                    else -> showAddressDialog()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showAddressDialog() {
        val input = EditText(this).apply {
            hint = "https://..."
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine(true)
        }
        AlertDialog.Builder(this)
            .setTitle("Enter address")
            .setView(input)
            .setPositiveButton("Open") { _, _ ->
                var url = input.text.toString().trim()
                if (url.isNotBlank() && !url.startsWith("http://") && !url.startsWith("https://")) {
                    url = "https://$url"
                }
                if (url.isNotBlank()) openNewTab(url)
            }
            .setNegativeButton("Cancel", null)
            .show()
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
        toolbar.visibility = if (full) View.GONE else View.VISIBLE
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

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density + 0.5f).toInt()
}
