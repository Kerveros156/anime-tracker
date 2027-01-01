import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, RefreshCw } from 'lucide-react'
import { api } from './api'
import { cn } from './lib/format'
import { normalizeTheme, themeById } from './themes'
import { MobileNav, NAV_ITEMS, Sidebar } from './components/Sidebar'
import TopBar from './components/TopBar'
import ChatView from './components/ChatView'
import MyListView from './components/MyListView'
import StatusView from './components/StatusView'
import RecommendationsView from './components/RecommendationsView'
import SettingsModal from './components/SettingsModal'
import ModelPickerModal from './components/ModelPickerModal'
import UpdateBanner from './components/UpdateBanner'
import UpdateModal from './components/UpdateModal'
import TrackingPrompt from './components/TrackingPrompt'
import TrackingBanner from './components/TrackingBanner'
import Toasts from './components/Toasts'

const EMPTY_STATS = {
  entries: 0,
  active: 0,
  anime: 0,
  manga: 0,
  ranked: 0,
  categories: { NON_ROMANCE: 0, ROMANCE: 0 },
}
const FALLBACK_MODEL = 'gemma4:12b'

export default function App() {
  const [tab, setTab] = useState('chat')
  const [settings, setSettings] = useState(null)
  const [activeModel, setActiveModel] = useState(null)
  const [uiTheme, setUiTheme] = useState(() => normalizeTheme(document.documentElement.dataset.theme))

  const [online, setOnline] = useState(null)
  const [models, setModels] = useState([])
  const [loaded, setLoaded] = useState([])
  const [refreshingModels, setRefreshingModels] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [unloading, setUnloading] = useState(false)
  const [backendDown, setBackendDown] = useState(false)

  const [stats, setStats] = useState(EMPTY_STATS)
  const [refreshKey, setRefreshKey] = useState(0)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [toasts, setToasts] = useState([])

  // Desktop-product state: model catalog / onboarding, health, in-app updates.
  const [health, setHealth] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [bootSettled, setBootSettled] = useState(false)
  const [catalogSettled, setCatalogSettled] = useState(false)
  const [onboardingResolved, setOnboardingResolved] = useState(false)
  const [modelsModalOpen, setModelsModalOpen] = useState(false)
  const [startingOllama, setStartingOllama] = useState(false)
  const [updateInfo, setUpdateInfo] = useState(null)
  const [updateModalOpen, setUpdateModalOpen] = useState(false)
  const [checkingUpdate, setCheckingUpdate] = useState(false)

  // Optional managed-browser watch/read tracking.
  const [tracking, setTracking] = useState(null)
  const [trackingBusy, setTrackingBusy] = useState(null)
  const trackingRevisionRef = useRef(-1)
  const trackingBusyRef = useRef(null)

  const onlineRef = useRef(null)
  const activeModelRef = useRef(null)
  const switchingRef = useRef(false)
  const settingDefaultRef = useRef(false)
  const unloadingRef = useRef(false)
  const backendDownRef = useRef(false)
  const toastIdRef = useRef(0)
  const timersRef = useRef(new Set())
  const checkingUpdateRef = useRef(false)
  const startingOllamaRef = useRef(false)
  const onboardingAutoMarkedRef = useRef(false)
  const themeRequestRef = useRef(0)

  useEffect(() => {
    activeModelRef.current = activeModel
  }, [activeModel])

  useEffect(() => {
    const root = document.documentElement
    root.dataset.theme = uiTheme
    const meta = document.querySelector('meta[name="theme-color"]')
    if (meta) meta.setAttribute('content', themeById(uiTheme).themeColor)
  }, [uiTheme])

  useEffect(() => {
    backendDownRef.current = backendDown
  }, [backendDown])

  useEffect(
    () => () => {
      for (const timer of timersRef.current) window.clearTimeout(timer)
      timersRef.current.clear()
    },
    [],
  )

  // ---------------------------------------------------------------- toasts
  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id))
  }, [])

  const notify = useCallback((message, type = 'info') => {
    if (!message) return
    toastIdRef.current += 1
    const id = toastIdRef.current
    setToasts((prev) => [...prev.slice(-3), { id, message, type }])
    const timer = window.setTimeout(() => {
      timersRef.current.delete(timer)
      setToasts((prev) => prev.filter((toast) => toast.id !== id))
    }, 5600)
    timersRef.current.add(timer)
  }, [])

  // ---------------------------------------------------------------- data
  const loadStats = useCallback(async () => {
    try {
      const data = await api.stats()
      setStats({ ...EMPTY_STATS, ...(data || {}) })
    } catch {
      // sidebar counters are non-critical; keep the last known values
    }
  }, [])

  const handleDataChanged = useCallback(() => {
    loadStats()
    setRefreshKey((key) => key + 1)
  }, [loadStats])

  // ---------------------------------------------------------------- tracking
  const applyTrackingStatus = useCallback(
    (data) => {
      if (!data) return
      setTracking(data)
      if (data.revision != null && data.revision !== trackingRevisionRef.current) {
        const hadRevision = trackingRevisionRef.current !== -1
        trackingRevisionRef.current = data.revision
        // The first status load only establishes the baseline.
        if (hadRevision) handleDataChanged()
      }
    },
    [handleDataChanged],
  )

  useEffect(() => {
    let cancelled = false
    let timer = null
    let inFlight = false
    const clearTimer = () => {
      if (timer) {
        window.clearTimeout(timer)
        timer = null
      }
    }
    const schedule = (delay) => {
      clearTimer()
      if (cancelled || document.hidden) return
      timer = window.setTimeout(() => {
        timer = null
        poll()
      }, delay)
    }
    const poll = async () => {
      if (cancelled || inFlight) return
      inFlight = true
      let delay = 5000
      try {
        const data = await api.getTrackingStatus()
        if (cancelled) return
        applyTrackingStatus(data)
        if (data?.active_session) delay = 1200
        else if (data?.state === 'enabled') delay = 3000
        else delay = 8000
      } catch {
        delay = 5000
      } finally {
        inFlight = false
        schedule(delay)
      }
    }
    const onVisibility = () => {
      if (document.hidden) clearTimer()
      else poll()
    }
    document.addEventListener('visibilitychange', onVisibility)
    poll()
    return () => {
      cancelled = true
      clearTimer()
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [applyTrackingStatus])

  const beginTrackingAction = useCallback((key) => {
    if (trackingBusyRef.current) return false
    trackingBusyRef.current = key
    setTrackingBusy(key)
    return true
  }, [])

  const endTrackingAction = useCallback(() => {
    trackingBusyRef.current = null
    setTrackingBusy(null)
  }, [])

  const handleTrackingFeature = useCallback(
    async (action) => {
      if (!beginTrackingAction(action)) return
      try {
        const data = await api.setTrackingFeature(action)
        applyTrackingStatus(data)
        if (action === 'enable') {
          const unavailable = data?.browser_available === false
          notify(
            unavailable
              ? 'Watch/Read tracking is on, but the managed browser is not available in this build.'
              : 'Watch/Read tracking is on. Use Watch or Read on an active title.',
            unavailable ? 'info' : 'success',
          )
        }
      } catch (err) {
        notify(err?.message || 'Could not update watch/read tracking.', 'error')
      } finally {
        endTrackingAction()
      }
    },
    [applyTrackingStatus, beginTrackingAction, endTrackingAction, notify],
  )

  const handleTrackEntry = useCallback(
    async (entry) => {
      if (!entry) return
      if (tracking && tracking.state !== 'enabled') {
        notify('Turn on Watch/Read tracking in Settings first.', 'info')
        return
      }
      if (!beginTrackingAction(`open:${entry.id}`)) return
      try {
        const data = await api.openTracking(entry.id)
        applyTrackingStatus(data)
      } catch (err) {
        notify(err?.message || 'Could not open the managed browser.', 'error')
      } finally {
        endTrackingAction()
      }
    },
    [applyTrackingStatus, beginTrackingAction, endTrackingAction, notify, tracking],
  )

  const handleCloseTracking = useCallback(async () => {
    if (!beginTrackingAction('close')) return
    try {
      const data = await api.closeTracking()
      applyTrackingStatus(data)
    } catch (err) {
      notify(err?.message || 'Could not close the managed browser.', 'error')
    } finally {
      endTrackingAction()
    }
  }, [applyTrackingStatus, beginTrackingAction, endTrackingAction, notify])

  const handleUndoTracking = useCallback(
    async (eventId) => {
      if (!beginTrackingAction('undo')) return
      try {
        const data = await api.undoTrackingEvent(eventId)
        applyTrackingStatus(data)
        handleDataChanged()
        notify('Progress change undone.', 'success')
      } catch (err) {
        notify(err?.message || 'Could not undo that progress update.', 'error')
      } finally {
        endTrackingAction()
      }
    },
    [applyTrackingStatus, beginTrackingAction, endTrackingAction, handleDataChanged, notify],
  )

  const handleTrackingChanged = useCallback(
    (data) => {
      applyTrackingStatus(data)
    },
    [applyTrackingStatus],
  )

  // ---------------------------------------------------------------- catalog / updates
  const loadCatalog = useCallback(async ({ silent = false } = {}) => {
    try {
      const data = await api.getModelsCatalog()
      setCatalog(data)
      return data
    } catch (err) {
      if (!silent && err?.code === 'backend_offline') setBackendDown(true)
      return null
    }
  }, [])

  const checkUpdates = useCallback(
    async (force = false) => {
      if (checkingUpdateRef.current) return null
      checkingUpdateRef.current = true
      setCheckingUpdate(true)
      try {
        const data = await api.checkUpdates(force)
        setUpdateInfo(data)
        return data
      } catch (err) {
        if (err?.code === 'backend_offline') setBackendDown(true)
        const message = err?.message || 'Could not check for updates.'
        if (force) {
          setUpdateInfo((prev) => ({ ...(prev || {}), update_available: false, error: message }))
          notify(message, 'error')
        }
        return null
      } finally {
        checkingUpdateRef.current = false
        setCheckingUpdate(false)
      }
    },
    [notify],
  )

  // ---------------------------------------------------------------- Ollama
  const refreshTags = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setRefreshingModels(true)
    try {
      const tags = await api.getOllamaTags()
      const isOnline = Boolean(tags?.online)
      onlineRef.current = isOnline
      setOnline(isOnline)
      setModels(isOnline && Array.isArray(tags?.models) ? tags.models : [])
      setBackendDown(false)
      if (!isOnline) {
        setLoaded([])
      } else {
        try {
          const ps = await api.getOllamaPs()
          onlineRef.current = Boolean(ps?.online)
          setOnline(Boolean(ps?.online))
          setLoaded(ps?.online && Array.isArray(ps?.models) ? ps.models : [])
        } catch {
          // keep the tags result if the ps call hiccups
        }
      }
      return tags
    } catch (err) {
      if (err?.code === 'backend_offline') setBackendDown(true)
      return null
    } finally {
      if (!silent) setRefreshingModels(false)
    }
  }, [])

  const refreshPs = useCallback(async () => {
    try {
      const ps = await api.getOllamaPs()
      const isOnline = Boolean(ps?.online)
      const wasOffline = onlineRef.current === false
      const wasBackendDown = backendDownRef.current
      onlineRef.current = isOnline
      backendDownRef.current = false
      setOnline(isOnline)
      setLoaded(isOnline && Array.isArray(ps?.models) ? ps.models : [])
      setBackendDown(false)
      if (isOnline && (wasOffline || wasBackendDown)) {
        await refreshTags({ silent: true })
      }
      return ps
    } catch (err) {
      if (err?.code === 'backend_offline') {
        backendDownRef.current = true
        setBackendDown(true)
      }
      return null
    }
  }, [refreshTags])

  const handleRetryConnection = useCallback(() => {
    refreshTags()
    loadCatalog({ silent: true })
  }, [loadCatalog, refreshTags])

  const handleStartOllama = useCallback(async () => {
    if (startingOllamaRef.current) return null
    startingOllamaRef.current = true
    setStartingOllama(true)
    try {
      const result = await api.startOllama()
      if (result?.online) {
        await refreshTags()
        await loadCatalog({ silent: true })
        notify('Ollama is online.', 'success')
      } else {
        notify(result?.error || 'Ollama is still starting up. Try again in a moment.', 'info')
        refreshTags({ silent: true })
        loadCatalog({ silent: true })
      }
      return result
    } catch (err) {
      notify(err?.message || 'Could not start Ollama.', 'error')
      return null
    } finally {
      startingOllamaRef.current = false
      setStartingOllama(false)
    }
  }, [loadCatalog, notify, refreshTags])

  const handleUseCatalogModel = useCallback(
    async (entry, { suggestedCtx = false } = {}) => {
      if (!entry?.model) return { ok: false, message: 'Unknown model.' }
      try {
        let updated = null
        if (suggestedCtx) {
          const result = await api.completeOnboarding({
            default_model: entry.model,
            ...(entry.suggested_num_ctx ? { num_ctx: entry.suggested_num_ctx } : {}),
          })
          updated = result?.settings || null
          setOnboardingResolved(true)
          setCatalog((prev) => (prev ? { ...prev, onboarding_complete: true } : prev))
        } else {
          updated = await api.updateSettings({ default_model: entry.model })
        }
        if (updated) setSettings(updated)

        let switchError = null
        try {
          await api.switchModel(entry.model)
        } catch (err) {
          switchError = err
        }
        setActiveModel(entry.model)
        await refreshPs()
        await refreshTags({ silent: true })
        if (switchError) {
          notify(switchError.message || `Saved ${entry.model} as default, but could not load it yet.`, 'error')
        } else {
          notify(`${entry.name || entry.model} is ready — now using ${entry.model}.`, 'success')
        }
        return { ok: true }
      } catch (err) {
        if (err?.code === 'backend_offline') setBackendDown(true)
        const message = err?.message || 'Could not use that model.'
        notify(message, 'error')
        return { ok: false, message }
      }
    },
    [notify, refreshPs, refreshTags],
  )

  const handleSkipOnboarding = useCallback(async () => {
    setOnboardingResolved(true)
    setCatalog((prev) => (prev ? { ...prev, onboarding_complete: true } : prev))
    try {
      await api.completeOnboarding({})
    } catch {
      // Non-fatal: the choice is remembered on the next successful save.
    }
    notify('No problem — you can install an AI model anytime from the model menu.', 'info')
  }, [notify])

  const handleDismissUpdate = useCallback(async () => {
    const version = updateInfo?.latest_version
    if (!version) return
    setUpdateInfo((prev) => (prev ? { ...prev, dismissed: true, dismissed_version: version } : prev))
    try {
      await api.dismissUpdate(version)
    } catch {
      // Dismissal is best-effort; the banner stays hidden for this session either way.
    }
  }, [updateInfo?.latest_version])

  const openModelsModal = useCallback(() => {
    setModelsModalOpen(true)
    loadCatalog({ silent: true })
  }, [loadCatalog])

  // Initial boot: settings + stats + Ollama discovery + health/catalog/update check.
  useEffect(() => {
    let cancelled = false
    const bootstrap = async () => {
      try {
        const data = await api.getSettings()
        if (cancelled) return
        setSettings(data)
        if (data?.ui_theme) setUiTheme(normalizeTheme(data.ui_theme))
        setActiveModel((prev) => prev || data?.default_model || FALLBACK_MODEL)
        backendDownRef.current = false
        setBackendDown(false)
      } catch (err) {
        if (cancelled) return
        if (err?.code === 'backend_offline') {
          backendDownRef.current = true
          setBackendDown(true)
        }
        setActiveModel((prev) => prev || FALLBACK_MODEL)
      }
      if (!cancelled) {
        loadStats()
        refreshTags()
      }
      try {
        const h = await api.health()
        if (!cancelled) setHealth(h)
      } catch {
        // health is optional; settings already carry what the UI needs
      }
      try {
        const c = await api.getModelsCatalog()
        if (!cancelled) setCatalog(c)
      } catch {
        // catalog is retried when the model manager or onboarding opens
      }
      if (!cancelled) setCatalogSettled(true)
    }
    bootstrap()
    const settleTimer = window.setTimeout(() => setBootSettled(true), 1800)
    const updateTimer = window.setTimeout(() => {
      if (!document.hidden) checkUpdates(false)
    }, 3200)
    return () => {
      cancelled = true
      window.clearTimeout(settleTimer)
      window.clearTimeout(updateTimer)
    }
  }, [loadStats, refreshTags, checkUpdates])

  // Keep catalog in sync when Ollama comes online or goes away.
  useEffect(() => {
    if (online === true && catalog?.ollama_online === false) loadCatalog({ silent: true })
  }, [online, catalog?.ollama_online, loadCatalog])

  useEffect(() => {
    if (catalog?.ollama_online === true && online === false) refreshTags({ silent: true })
  }, [catalog?.ollama_online, online, refreshTags])

  // Long-lived sessions: re-check for updates every four hours.
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden) checkUpdates(false)
    }, 4 * 60 * 60 * 1000)
    return () => window.clearInterval(timer)
  }, [checkUpdates])

  // Returning users who already have a catalog model installed skip onboarding.
  useEffect(() => {
    if (!catalog || catalog.onboarding_complete) return
    const hasInstalled = Array.isArray(catalog.models) && catalog.models.some((item) => item.installed === true)
    if (hasInstalled && !onboardingAutoMarkedRef.current) {
      onboardingAutoMarkedRef.current = true
      setOnboardingResolved(true)
      api.completeOnboarding({}).catch(() => {})
    }
  }, [catalog])

  // Poll /api/ps every 5 seconds for live VRAM state; rediscover models periodically.
  useEffect(() => {
    const psTimer = window.setInterval(() => {
      if (!document.hidden) refreshPs()
    }, 5000)
    const tagsTimer = window.setInterval(() => {
      if (!document.hidden) refreshTags({ silent: true })
    }, 30000)
    const onVisible = () => {
      if (document.hidden) return
      refreshPs()
      refreshTags({ silent: true })
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(psTimer)
      window.clearInterval(tagsTimer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refreshPs, refreshTags])

  const handleSelectModel = useCallback(
    async (model) => {
      if (!model || switchingRef.current) return
      switchingRef.current = true
      setSwitching(true)
      try {
        const result = await api.switchModel(model)
        setActiveModel(model)
        await refreshPs()
        await refreshTags({ silent: true })
        const unloadedNames = Array.isArray(result?.unloaded) ? result.unloaded : []
        if (unloadedNames.length > 0) {
          notify(`Active model: ${model}. Unloaded ${unloadedNames.join(', ')} to free VRAM.`, 'success')
        } else {
          notify(`Active model switched to ${model}.`, 'success')
        }
      } catch (err) {
        if (err?.code === 'backend_offline') setBackendDown(true)
        notify(err?.message || `Could not switch to ${model}.`, 'error')
        refreshPs()
      } finally {
        switchingRef.current = false
        setSwitching(false)
      }
    },
    [notify, refreshPs, refreshTags],
  )

  const handleSetDefault = useCallback(
    async (model) => {
      if (!model || settingDefaultRef.current) return
      settingDefaultRef.current = true
      try {
        const updated = await api.updateSettings({ default_model: model })
        setSettings(updated)
        if (model !== activeModelRef.current) {
          let result = null
          try {
            result = await api.switchModel(model)
          } catch {
            // The default was saved even if unloading the previous model failed.
          }
          setActiveModel(model)
          await refreshPs()
          const unloadedNames = Array.isArray(result?.unloaded) ? result.unloaded : []
          notify(
            unloadedNames.length > 0
              ? `${model} is now your default model. Unloaded ${unloadedNames.join(', ')} to free VRAM.`
              : `${model} is now your default model.`,
            'success',
          )
        } else {
          notify(`${model} is now your default model.`, 'success')
        }
        await refreshTags({ silent: true })
      } catch (err) {
        notify(err?.message || 'Could not set the default model.', 'error')
      } finally {
        settingDefaultRef.current = false
      }
    },
    [notify, refreshPs, refreshTags],
  )

  const handleUnload = useCallback(async () => {
    if (unloadingRef.current) return
    unloadingRef.current = true
    setUnloading(true)
    try {
      const result = await api.unloadModel(activeModelRef.current)
      await refreshPs()
      notify(result?.message || 'Unloaded the model from VRAM.', 'success')
    } catch (err) {
      if (err?.code === 'backend_offline') setBackendDown(true)
      notify(err?.message || 'Could not unload the model.', 'error')
      refreshPs()
    } finally {
      unloadingRef.current = false
      setUnloading(false)
    }
  }, [notify, refreshPs])

  const handleSettingsUpdated = useCallback((updated) => {
    if (!updated) return
    setSettings(updated)
    setActiveModel((prev) => prev || updated.default_model)
  }, [])

  const handleThemeChange = useCallback(
    async (nextTheme) => {
      const themeId = normalizeTheme(nextTheme)
      const previous = normalizeTheme(settings?.ui_theme)
      if (themeId === normalizeTheme(uiTheme)) return
      const requestId = themeRequestRef.current + 1
      themeRequestRef.current = requestId
      setUiTheme(themeId)
      setSettings((prev) => (prev ? { ...prev, ui_theme: themeId } : prev))
      try {
        const updated = await api.updateSettings({ ui_theme: themeId })
        if (themeRequestRef.current !== requestId) return
        if (updated) setSettings((prev) => (prev ? { ...prev, ...updated } : updated))
      } catch (err) {
        if (themeRequestRef.current !== requestId) return
        setUiTheme(previous)
        setSettings((prev) => (prev ? { ...prev, ui_theme: previous } : prev))
        notify(err?.message || 'Could not save the theme.', 'error')
      }
    },
    [notify, settings?.ui_theme, uiTheme],
  )

  const currentModel = activeModel || settings?.default_model || FALLBACK_MODEL
  const defaultModel = settings?.default_model || FALLBACK_MODEL
  const modelInstalled = online === true ? models.some((model) => model.name === currentModel) : null

  const navItem = useMemo(() => NAV_ITEMS.find((item) => item.id === tab) || NAV_ITEMS[0], [tab])

  const catalogHasInstalled = Boolean(catalog?.models?.some((item) => item.installed === true))
  const onboardingOpen = Boolean(
    bootSettled &&
      catalog &&
      catalog.onboarding_complete === false &&
      !onboardingResolved &&
      !catalogHasInstalled,
  )
  const trackingPromptOpen = Boolean(
    tracking &&
      tracking.state === 'unset' &&
      bootSettled &&
      catalogSettled &&
      !onboardingOpen,
  )

  const engineProps = {
    activeModel: currentModel,
    settings,
    ollamaOnline: online,
    modelInstalled,
    onManageModels: openModelsModal,
  }

  return (
    <div className="app-bg flex h-full min-h-0 overflow-hidden text-ink">
      <Sidebar tab={tab} onNavigate={setTab} stats={stats} onOpenSettings={() => setSettingsOpen(true)} />

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <TopBar
          title={navItem.title}
          subtitle={
            tab === 'list' && settings?.romance_category
              ? settings.separate_media_rankings
                ? 'Anime, Manga, and Romance rankings'
                : 'General and Romance rankings'
              : navItem.subtitle
          }
          activeModel={currentModel}
          defaultModel={defaultModel}
          models={models}
          loaded={loaded}
          online={online}
          onSelectModel={handleSelectModel}
          onSetDefault={handleSetDefault}
          onRefreshModels={() => refreshTags()}
          refreshingModels={refreshingModels}
          switching={switching}
          unloading={unloading}
          onUnload={handleUnload}
          onOpenSettings={() => setSettingsOpen(true)}
          onManageModels={openModelsModal}
          onStartOllama={handleStartOllama}
          startingOllama={startingOllama}
          numCtx={settings?.num_ctx}
          keepAlive={settings?.keep_alive}
        />

        <UpdateBanner
          info={updateInfo}
          onOpen={() => setUpdateModalOpen(true)}
          onDismiss={handleDismissUpdate}
        />

        {backendDown && (
          <div
            role="alert"
            className="mx-3 mt-3 flex items-center justify-between gap-3 rounded-xl border-[1.5px] border-rose-700/35 bg-rose-100/80 px-4 py-2.5 text-[12.5px] leading-relaxed text-rose-950 shadow-xs sm:mx-4 lg:mx-8"
          >
            <span className="flex min-w-0 items-start gap-2">
              <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-700" />
              <span>
                Can&apos;t reach the local Anime Tracker service. Try closing and reopening the app — retrying
                automatically.
              </span>
            </span>
            <button
              type="button"
              onClick={() => {
                refreshPs()
                refreshTags({ silent: true })
                loadStats()
              }}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border-[1.5px] border-rose-800/35 bg-paper-50 px-2.5 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-rose-900 transition-colors hover:bg-rose-100"
            >
              <RefreshCw size={12} />
              Retry
            </button>
          </div>
        )}

        <TrackingBanner
          tracking={tracking}
          busy={trackingBusy === 'close' || trackingBusy === 'undo'}
          onCloseSession={handleCloseTracking}
          onUndo={handleUndoTracking}
          onDismissError={handleCloseTracking}
        />

        <main className="relative min-h-0 flex-1 overflow-hidden">
          <div className={cn('h-full', tab === 'chat' ? 'block' : 'hidden')} aria-hidden={tab !== 'chat'}>
            <ChatView
              {...engineProps}
              models={models}
              refreshPs={refreshPs}
              onDataChanged={handleDataChanged}
              onRetryConnection={handleRetryConnection}
              onOpenSettings={() => setSettingsOpen(true)}
              notify={notify}
            />
          </div>
          <div className={cn('h-full', tab === 'list' ? 'block' : 'hidden')} aria-hidden={tab !== 'list'}>
            <MyListView
              refreshKey={refreshKey}
              onDataChanged={handleDataChanged}
              notify={notify}
              romanceMode={Boolean(settings?.romance_category)}
            />
          </div>
          <div className={cn('h-full', tab === 'status' ? 'block' : 'hidden')} aria-hidden={tab !== 'status'}>
            <StatusView
              refreshKey={refreshKey}
              onDataChanged={handleDataChanged}
              onNavigate={setTab}
              notify={notify}
              totalEntries={stats.entries}
              romanceMode={Boolean(settings?.romance_category)}
              categoryCounts={stats.categories}
              tracking={tracking}
              trackingBusy={trackingBusy}
              onTrack={handleTrackEntry}
              onOpenTrackingSettings={() => setSettingsOpen(true)}
            />
          </div>
          <div
            className={cn('h-full', tab === 'recommendations' ? 'block' : 'hidden')}
            aria-hidden={tab !== 'recommendations'}
          >
            <RecommendationsView
              {...engineProps}
              refreshKey={refreshKey}
              hasEntries={stats.entries > 0}
              onDataChanged={handleDataChanged}
              onNavigate={setTab}
              onRetryConnection={handleRetryConnection}
              notify={notify}
            />
          </div>
        </main>

        <MobileNav tab={tab} onNavigate={setTab} onOpenSettings={() => setSettingsOpen(true)} stats={stats} />
      </div>

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        settings={settings}
        onSettingsUpdated={handleSettingsUpdated}
        onDataChanged={handleDataChanged}
        notify={notify}
        ollamaOnline={online}
        activeModel={currentModel}
        health={health}
        updateInfo={updateInfo}
        checkingUpdate={checkingUpdate}
        onCheckUpdates={checkUpdates}
        onOpenUpdateModal={() => setUpdateModalOpen(true)}
        onOpenModels={openModelsModal}
        theme={uiTheme}
        onThemeChange={handleThemeChange}
        tracking={tracking}
        onTrackingChanged={handleTrackingChanged}
      />

      <ModelPickerModal
        open={onboardingOpen}
        mode="onboarding"
        catalog={catalog}
        activeModel={currentModel}
        onRefreshCatalog={loadCatalog}
        onUseModel={handleUseCatalogModel}
        onSkip={handleSkipOnboarding}
        notify={notify}
      />

      <ModelPickerModal
        open={!onboardingOpen && modelsModalOpen}
        mode="manage"
        catalog={catalog}
        activeModel={currentModel}
        onRefreshCatalog={loadCatalog}
        onUseModel={handleUseCatalogModel}
        onClose={() => {
          setModelsModalOpen(false)
          loadCatalog({ silent: true })
        }}
        notify={notify}
      />

      <UpdateModal
        open={updateModalOpen}
        info={updateInfo}
        health={health}
        onClose={() => setUpdateModalOpen(false)}
      />

      <TrackingPrompt
        open={trackingPromptOpen}
        busy={trackingBusy === 'enable' || trackingBusy === 'decline' ? trackingBusy : null}
        browserAvailable={tracking?.browser_available !== false}
        onEnable={() => handleTrackingFeature('enable')}
        onDecline={() => handleTrackingFeature('decline')}
      />

      <Toasts toasts={toasts} onDismiss={dismissToast} />
    </div>
  )
}
