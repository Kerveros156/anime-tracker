import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowUpCircle,
  CheckCircle2,
  Cpu,
  DatabaseBackup,
  Download,
  Eye,
  HardDriveDownload,
  Heart,
  KeyRound,
  Layers,
  Loader2,
  Palette,
  Smartphone,
  Power,
  PowerOff,
  RefreshCw,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api'
import { cn } from '../lib/format'
import { THEMES, normalizeTheme } from '../themes'

const MIN_CTX = 2048
const MAX_CTX = 65536
const CTX_STEP = 1024
const KEEP_ALIVE_RE = /^(?:-?\d+(?:\.\d+)?|(?:-?\d+(?:\.\d+)?(?:ns|us|µs|μs|ms|s|m|h))+)$/

const CTX_PRESETS = [
  { value: 8192, label: '8K' },
  { value: 8192 * 2, label: '16K' },
  { value: 32768, label: '32K' },
  { value: 65536, label: '64K' },
]

const KEEP_ALIVE_PRESETS = [
  { value: '5m', label: '5 min' },
  { value: '30m', label: '30 min' },
  { value: '1h', label: '1 hour' },
  { value: '-1', label: 'Forever' },
]

const LIST_OPTIONS = [
  {
    key: 'romance_category',
    label: 'Treat romance as a separate category',
    description: 'Adds a Romance filter for anime and manga with the Romance genre. Those titles share a Romance ranking. All other titles share the General ranking.',
    icon: Heart,
  },
  {
    key: 'separate_media_rankings',
    label: 'Rank Anime and Manga separately',
    description: 'When Romance is a separate category, split General into Anime and Manga rankings. Anime, Manga, and Romance each start at #1.',
    icon: Layers,
  },
]

function formatCtx(value) {
  const num = Number(value) || 0
  if (num >= 1024) {
    const k = num / 1024
    return `${Number.isInteger(k) ? k : k.toFixed(1)}K`
  }
  return String(num)
}

function formatLocalTime(value) {
  if (!value) return 'never'
  try {
    return new Date(value).toLocaleString()
  } catch {
    return String(value)
  }
}

function ThemePreview({ theme }) {
  const p = theme.preview
  return (
    <div
      aria-hidden="true"
      data-theme={theme.id}
      className="relative flex h-[96px] w-full overflow-hidden"
      style={{
        background: p.bg,
        backgroundImage: p.pattern,
        backgroundSize: p.patternSize,
        border: `1.5px solid ${p.border}`,
        borderRadius: p.radius,
        fontFamily: p.font,
      }}
    >
      <div
        className="flex w-[27%] flex-col gap-1.5 p-2"
        style={{ background: p.side, borderRight: `1px solid ${p.sideBorder}` }}
      >
        <span className="flex items-center gap-1">
          <span className="h-3 w-3" style={{ background: p.accent, borderRadius: p.radius }} />
          <span className="h-1.5 w-6 rounded-full" style={{ background: p.onSide, opacity: 0.85 }} />
        </span>
        <span className="mt-1 h-1.5 w-full rounded-full" style={{ background: p.accent, opacity: 0.9 }} />
        <span className="h-1.5 w-3/4 rounded-full" style={{ background: p.onSide, opacity: 0.3 }} />
        <span className="h-1.5 w-2/3 rounded-full" style={{ background: p.onSide, opacity: 0.3 }} />
        <span className="mt-auto h-3 w-full" style={{ background: p.chip, borderRadius: p.radius }} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5 p-2">
        <div className="flex items-center justify-between gap-1.5">
          <span className="h-2 w-1/2 rounded-full" style={{ background: p.text, opacity: 0.9 }} />
          <span className="h-3 w-7" style={{ background: p.accent, borderRadius: p.radius }} />
        </div>
        <div className="flex min-h-0 flex-1 gap-1.5">
          <div
            className="flex min-w-0 flex-1 flex-col gap-1 p-1.5"
            style={{
              background: p.card,
              border: `1px solid ${p.cardBorder}`,
              borderRadius: p.radius,
              boxShadow: p.cardShadow,
            }}
          >
            <span className="h-1.5 w-3/4 rounded-full" style={{ background: p.text, opacity: 0.75 }} />
            <span className="h-1.5 w-1/2 rounded-full" style={{ background: p.text, opacity: 0.3 }} />
            <span className="mt-auto h-2.5 w-9" style={{ background: p.accent, borderRadius: p.radius }} />
          </div>
          <div className="flex w-6 flex-col gap-1">
            <span className="h-4 w-full" style={{ background: p.chip, borderRadius: p.radius }} />
            <span
              className="h-4 w-full"
              style={{ background: p.card, border: `1px solid ${p.cardBorder}`, borderRadius: p.radius }}
            />
            <span className="mt-auto h-2 w-full" style={{ background: p.accent, borderRadius: p.radius, opacity: 0.85 }} />
          </div>
        </div>
      </div>
    </div>
  )
}

export default function SettingsModal({
  open,
  onClose,
  settings,
  onSettingsUpdated,
  onDataChanged,
  notify,
  ollamaOnline,
  activeModel,
  health,
  updateInfo,
  checkingUpdate,
  onCheckUpdates,
  onOpenUpdateModal,
  onOpenModels,
  theme,
  onThemeChange,
  tracking: trackingProp,
  onTrackingChanged,
}) {
  const [numCtx, setNumCtx] = useState(settings?.num_ctx ?? 32768)
  const [keepAlive, setKeepAlive] = useState(settings?.keep_alive ?? '5m')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const [listSettingSaving, setListSettingSaving] = useState(null)
  const [listSettingError, setListSettingError] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const [syncError, setSyncError] = useState(null)
  const [syncResult, setSyncResult] = useState(null)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState(null)
  const [trackingState, setTrackingState] = useState(trackingProp || null)
  const [trackingAction, setTrackingAction] = useState(null)
  const [trackingError, setTrackingError] = useState(null)
  const [confirmRemoveTracking, setConfirmRemoveTracking] = useState(false)
  const [mobileState, setMobileState] = useState(null)
  const [mobileBusy, setMobileBusy] = useState(null)
  const [mobileError, setMobileError] = useState(null)
  const [pairing, setPairing] = useState(null)
  const panelRef = useRef(null)
  const tracking = trackingState || trackingProp
  const mobile = mobileState

  useEffect(() => {
    if (!open) return
    setNumCtx(Number(settings?.num_ctx ?? 32768))
    setKeepAlive(settings?.keep_alive ?? '5m')
    setSaveError(null)
    setListSettingError(null)
    setSyncError(null)
    setExportError(null)
    setTrackingError(null)
    setConfirmRemoveTracking(false)
    setMobileError(null)
    setPairing(null)
  }, [open, settings?.num_ctx, settings?.keep_alive])

  useEffect(() => {
    if (trackingProp) setTrackingState(trackingProp)
  }, [trackingProp])

  useEffect(() => {
    if (!open) return undefined
    let cancelled = false
    api
      .getTrackingStatus()
      .then((data) => {
        if (cancelled || !data) return
        setTrackingState(data)
        onTrackingChanged?.(data)
      })
      .catch(() => {
        // The status stays at the last known value.
      })
    api
      .getMobileTrackingStatus()
      .then((data) => {
        if (cancelled || !data) return
        setMobileState(data)
      })
      .catch(() => {
        // Phone tracking status stays at the last known value.
      })
    return () => {
      cancelled = true
    }
  }, [open, onTrackingChanged])

  const refreshMobileStatus = async () => {
    try {
      const data = await api.getMobileTrackingStatus()
      if (data) setMobileState(data)
    } catch {
      // Keep the last known status.
    }
  }

  const handleMobileToggle = async (enable) => {
    if (mobileBusy) return
    setMobileBusy(enable ? 'enable' : 'disable')
    setMobileError(null)
    try {
      const data = await api.setMobileTrackingEnabled(enable)
      setMobileState(data)
      if (!enable) setPairing(null)
      notify?.(
        enable
          ? 'Phone tracking is on. Generate a pairing code, then pair the Firefox extension.'
          : 'Phone tracking is off. Paired phones keep their pairing for next time.',
        'success',
      )
    } catch (err) {
      setMobileError(err?.message || 'Could not update phone tracking.')
    } finally {
      setMobileBusy(null)
    }
  }

  const handleCreatePairing = async () => {
    if (mobileBusy) return
    setMobileBusy('pair')
    setMobileError(null)
    try {
      const data = await api.createMobilePairing()
      setPairing(data)
    } catch (err) {
      setMobileError(err?.message || 'Could not create a pairing code.')
    } finally {
      setMobileBusy(null)
    }
  }

  const handleRevokeDevice = async (deviceId, name) => {
    if (mobileBusy) return
    setMobileBusy(`revoke:${deviceId}`)
    setMobileError(null)
    try {
      const data = await api.revokeMobileDevice(deviceId)
      setMobileState(data)
      notify?.(`${name || 'Phone'} was unpaired. Its token no longer works.`, 'success')
    } catch (err) {
      setMobileError(err?.message || 'Could not unpair that phone.')
    } finally {
      setMobileBusy(null)
    }
  }

  const handleTrackingAction = async (action) => {
    if (trackingAction) return
    setTrackingAction(action)
    setTrackingError(null)
    try {
      const updated = await api.setTrackingFeature(action)
      setTrackingState(updated)
      onTrackingChanged?.(updated)
      setConfirmRemoveTracking(false)
      const messages = {
        enable: 'Watch/Read tracking is on. Use Watch or Read on an active title.',
        disable: 'Watch/Read tracking is turned off. Your site links and browser data are kept.',
        uninstall:
          'Tracking removed. The managed browser profile, filter cache, site links and tracking history were deleted.',
      }
      notify?.(messages[action] || 'Tracking settings updated.', 'success')
      if (action === 'uninstall') {
        setMobileState(null)
        setPairing(null)
        onDataChanged?.()
      }
      await refreshMobileStatus()
    } catch (err) {
      setTrackingError(err?.message || 'Could not update watch/read tracking.')
    } finally {
      setTrackingAction(null)
    }
  }

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') onClose?.()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  useEffect(() => {
    if (open) {
      setSyncResult(null)
      panelRef.current?.focus()
    }
  }, [open])

  const keepAliveTrimmed = keepAlive.trim()
  const keepAliveValid = KEEP_ALIVE_RE.test(keepAliveTrimmed)
  const numCtxValid = Number.isFinite(numCtx) && numCtx >= MIN_CTX && numCtx <= MAX_CTX

  const dirty = useMemo(() => {
    if (!settings) return false
    return Number(settings.num_ctx) !== Number(numCtx) || String(settings.keep_alive) !== keepAliveTrimmed
  }, [settings, numCtx, keepAliveTrimmed])

  const activeTheme = normalizeTheme(theme ?? settings?.ui_theme)

  if (!open) return null

  const handleSave = async () => {
    if (saving) return
    if (!keepAliveValid) {
      setSaveError('keep_alive should look like 5m, 30m, 1h30m, -1, or a number of seconds.')
      return
    }
    if (!numCtxValid) {
      setSaveError(`num_ctx must be between ${MIN_CTX} and ${MAX_CTX}.`)
      return
    }
    setSaving(true)
    setSaveError(null)
    try {
      const updated = await api.updateSettings({
        num_ctx: Math.round(Number(numCtx)),
        keep_alive: keepAliveTrimmed,
      })
      onSettingsUpdated?.(updated)
      notify?.('Engine settings saved. New chats and recommendations will use them.', 'success')
    } catch (err) {
      setSaveError(err?.message || 'Could not save settings.')
    } finally {
      setSaving(false)
    }
  }

  const handleListSettingToggle = async (key) => {
    if (listSettingSaving) return
    const next = !Boolean(settings?.[key])
    setListSettingSaving(key)
    setListSettingError(null)
    try {
      const updated = await api.updateSettings({ [key]: next })
      onSettingsUpdated?.(updated)
      onDataChanged?.()
    } catch (err) {
      setListSettingError(err?.message || 'Could not save your list settings.')
    } finally {
      setListSettingSaving(null)
    }
  }

  const handleSync = async () => {
    if (syncing) return
    setSyncing(true)
    setSyncError(null)
    setSyncResult(null)
    try {
      const result = await api.syncAniList()
      setSyncResult(result)
      notify?.(result.message || 'AniList data refreshed.', result.failed > 0 && result.updated === 0 ? 'error' : 'success')
      onDataChanged?.()
    } catch (err) {
      setSyncError(err?.message || 'Could not refresh AniList data. Check your internet connection and try again.')
    } finally {
      setSyncing(false)
    }
  }

  const handleExport = async () => {
    if (exporting) return
    setExporting(true)
    setExportError(null)
    try {
      const { blob, filename } = await api.exportData()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename || 'anime-tracker-backup.json'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 4000)
      notify?.(`Backup exported as ${filename}`, 'success')
    } catch (err) {
      setExportError(err?.message || 'Could not export your backup.')
    } finally {
      setExporting(false)
    }
  }

  const handleKeepAliveInput = (value) => {
    setKeepAlive(value)
    setSaveError(null)
  }

  return (
    <div
      className="fixed inset-0 z-[75] flex items-end justify-center overflow-y-auto bg-ink-950/70 p-0 sm:items-center sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose?.()
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        className="relative my-0 w-full max-w-2xl animate-fade-up rounded-t-2xl border-2 border-ink bg-paper-50 shadow-float outline-none sm:my-auto sm:rounded-2xl"
      >
        <div className="flex items-center justify-between gap-3 border-b-[1.5px] border-ink/10 px-5 py-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <span className="seal h-10 w-10 -rotate-2">
              <SlidersHorizontal size={17} />
            </span>
            <div className="min-w-0">
              <h2 id="settings-title" className="font-display text-[19px] font-extrabold tracking-tight text-ink">
                Settings &amp; Sync
              </h2>
              <p className="mt-0.5 truncate text-[11.5px] text-ink-500">
                Engine controls, AniList metadata and backups
              </p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="icon-btn" aria-label="Close settings">
            <X size={17} />
          </button>
        </div>

        <div className="max-h-[calc(100vh-88px)] space-y-4 overflow-y-auto p-5 sm:max-h-[calc(100vh-160px)] sm:p-6">
          {/* Appearance / themes */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex items-start gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-brand-50 text-brand-700">
                <Palette size={16} />
              </span>
              <div>
                <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">Appearance</h3>
                <p className="mt-0.5 text-[11.5px] leading-relaxed text-ink-500">
                  Pick a look for the interface. Changes apply instantly and are remembered on this PC.
                </p>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap justify-center gap-3">
              {THEMES.map((theme) => {
                const active = theme.id === activeTheme
                return (
                  <button
                    key={theme.id}
                    type="button"
                    onClick={() => onThemeChange?.(theme.id)}
                    aria-pressed={active}
                    className={cn(
                      'group w-full overflow-hidden rounded-2xl border-[1.5px] p-1.5 text-left transition-all sm:w-[calc((100%-1.5rem)/3)]',
                      active
                        ? 'border-ink bg-paper-100 shadow-nav'
                        : 'border-ink/20 bg-paper-50 hover:border-ink hover:bg-paper-100',
                    )}
                  >
                    <ThemePreview theme={theme} />
                    <div className="px-1.5 pb-1 pt-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-display text-[13.5px] font-bold tracking-tight text-ink">
                          {theme.name}
                        </span>
                        {active && (
                          <span className="chip border border-brand-600/40 bg-brand-50 text-[9px] text-brand-800">
                            Active
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] leading-snug text-ink-500">{theme.tagline}</p>
                    </div>
                  </button>
                )
              })}
            </div>
          </section>

          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">Rankings</h3>
            <div className="mt-1 divide-y divide-ink/15">
              {LIST_OPTIONS.map(({ key, label, description, icon: Icon }) => {
                const enabled = Boolean(settings?.[key])
                const requiresRomance = key === 'separate_media_rankings' && !settings?.romance_category
                return (
                  <div key={key} className="flex items-start gap-2.5 py-3 last:pb-0 sm:gap-3.5">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-brand-600/25 bg-brand-50 text-brand-700">
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] font-semibold text-ink">{label}</div>
                      <p className="mt-0.5 max-w-lg text-[11.5px] leading-relaxed text-ink-500">{description}</p>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={enabled}
                      aria-label={label}
                      disabled={Boolean(listSettingSaving) || !settings || requiresRomance}
                      onClick={() => handleListSettingToggle(key)}
                      className={cn(
                        'relative inline-flex h-8 w-14 shrink-0 items-center rounded-full border-[1.5px] transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                        enabled ? 'border-brand-700/40 bg-brand-600' : 'border-ink/25 bg-paper-200',
                      )}
                    >
                      <span className={cn(
                        'absolute left-0.5 flex h-6 w-6 items-center justify-center rounded-full border border-ink/20 bg-paper-50 shadow-xs transition-transform',
                        enabled ? 'translate-x-6' : 'translate-x-0',
                      )}>
                        {listSettingSaving === key && <Loader2 size={12} className="animate-spin text-ink-600" />}
                      </span>
                    </button>
                  </div>
                )
              })}
            </div>
            {listSettingError && (
              <div
                role="alert"
                className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {listSettingError}
              </div>
            )}
          </section>

          {/* Engine / context window */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-brand-50 text-brand-700">
                  <Cpu size={16} />
                </span>
                <div>
                  <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">Local model engine</h3>
                  <p className="mt-0.5 text-[11.5px] leading-relaxed text-ink-500">
                    Sent as <code className="rounded border border-ink/15 bg-paper-100 px-1 font-mono text-[10px] text-ink-700">options.num_ctx</code> and{' '}
                    <code className="rounded border border-ink/15 bg-paper-100 px-1 font-mono text-[10px] text-ink-700">keep_alive</code> on every Ollama call.
                  </p>
                </div>
              </div>
              <span
                className={cn(
                  'inline-flex shrink-0 items-center gap-1.5 rounded-md border-[1.5px] px-2 py-1 font-mono text-[10px] font-medium uppercase tracking-wide',
                  ollamaOnline
                    ? 'border-emerald-700/30 bg-emerald-600/10 text-emerald-800'
                    : 'border-ink/15 bg-paper-100 text-ink-500',
                )}
              >
                <span
                  className={cn(
                    'h-1.5 w-1.5 rounded-full',
                    ollamaOnline ? 'bg-emerald-600' : 'bg-ink-400',
                  )}
                />
                {ollamaOnline ? 'Ollama online' : 'Ollama offline'}
              </span>
            </div>

            {activeModel && (
              <div className="mt-3 rounded-lg border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-3 py-2 font-mono text-[10.5px] text-ink-600">
                Active model: <span className="font-semibold text-ink-900">{activeModel}</span>
              </div>
            )}

            <div className="mt-5">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <div>
                  <label htmlFor="num-ctx-range" className="block text-[12.5px] font-semibold text-ink">
                    Context window <span className="font-normal text-ink-500">(num_ctx)</span>
                  </label>
                  <p className="mt-0.5 text-[11px] text-ink-500">
                    Bigger keeps more chat history in mind, but uses more VRAM. Max 64K.
                  </p>
                </div>
                <div className="rounded-lg border-[1.5px] border-brand-600/50 bg-brand-50 px-2.5 py-1 font-mono text-[12.5px] font-bold text-brand-800">
                  {formatCtx(numCtx)} <span className="font-sans text-[10.5px] font-medium text-brand-700/80">tokens</span>
                </div>
              </div>

              <input
                id="num-ctx-range"
                type="range"
                min={MIN_CTX}
                max={MAX_CTX}
                step={CTX_STEP}
                value={numCtxValid ? numCtx : 32768}
                onChange={(event) => {
                  setNumCtx(Number(event.target.value))
                  setSaveError(null)
                }}
                className="range-brand mt-4 w-full"
                style={{
                  background: `linear-gradient(to right, rgb(var(--brand-500)) 0%, rgb(var(--brand-500)) ${((Number(numCtx) - MIN_CTX) / (MAX_CTX - MIN_CTX)) * 100}%, rgb(var(--ink) / 0.13) ${((Number(numCtx) - MIN_CTX) / (MAX_CTX - MIN_CTX)) * 100}%, rgb(var(--ink) / 0.13) 100%)`,
                }}
                aria-valuetext={`${numCtx} tokens`}
              />
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[10px] tabular-nums text-ink-500">
                  {MIN_CTX.toLocaleString()} min
                </span>
                <div className="flex flex-wrap items-center gap-1.5">
                  {CTX_PRESETS.map((preset) => (
                    <button
                      key={preset.value}
                      type="button"
                      onClick={() => {
                        setNumCtx(preset.value)
                        setSaveError(null)
                      }}
                      className={cn(
                        'rounded-lg border-[1.5px] px-2.5 py-1 font-mono text-[10.5px] font-semibold transition-all',
                        Number(numCtx) === preset.value
                          ? 'preset-active'
                          : 'border-ink/20 bg-paper-50 text-ink-600 hover:border-ink hover:bg-paper-100 hover:text-ink',
                      )}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
                <span className="font-mono text-[10px] tabular-nums text-ink-500">
                  {MAX_CTX.toLocaleString()} max
                </span>
              </div>
            </div>

            <div className="mt-5">
              <label htmlFor="keep-alive-input" className="block text-[12.5px] font-semibold text-ink">
                Keep model loaded <span className="font-normal text-ink-500">(keep_alive)</span>
              </label>
              <p className="mt-0.5 text-[11px] text-ink-500">
                How long Ollama keeps the model in VRAM after a request. Use −1 or Forever to never auto-unload.
              </p>
              <div className="mt-2.5 flex flex-col gap-2 sm:flex-row sm:items-center">
                <input
                  id="keep-alive-input"
                  type="text"
                  value={keepAlive}
                  onChange={(event) => handleKeepAliveInput(event.target.value)}
                  placeholder="5m"
                  spellCheck={false}
                  className={cn(
                    'field h-10 w-full font-mono text-[13px] sm:w-36',
                    !keepAliveValid && 'border-rose-600 focus:border-rose-700',
                  )}
                />
                <div className="flex flex-wrap items-center gap-1.5">
                  {KEEP_ALIVE_PRESETS.map((preset) => (
                    <button
                      key={preset.value}
                      type="button"
                      onClick={() => handleKeepAliveInput(preset.value)}
                      className={cn(
                        'rounded-lg border-[1.5px] px-2.5 py-1.5 font-mono text-[10.5px] font-semibold transition-all',
                        keepAliveTrimmed === preset.value
                          ? 'preset-active'
                          : 'border-ink/20 bg-paper-50 text-ink-600 hover:border-ink hover:bg-paper-100 hover:text-ink',
                      )}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>
              {!keepAliveValid && (
                <p className="mt-2 text-[11px] font-medium text-rose-800">
                  Use values like 5m, 30m, 1h30m, −1, or a number of seconds.
                </p>
              )}
            </div>

            {saveError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {saveError}
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-dashed border-ink/15 pt-4">
              {dirty && (
                <button
                  type="button"
                  onClick={() => {
                    setNumCtx(Number(settings?.num_ctx ?? 32768))
                    setKeepAlive(String(settings?.keep_alive ?? '5m'))
                    setSaveError(null)
                  }}
                  disabled={saving}
                  className="btn-ghost h-9 px-3.5 text-[12px]"
                >
                  Reset
                </button>
              )}
              <button
                type="button"
                onClick={handleSave}
                disabled={saving || !dirty || !keepAliveValid || !numCtxValid}
                className="btn-primary h-9 px-4 text-[12.5px]"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                {dirty ? 'Save engine settings' : 'Saved'}
              </button>
            </div>
          </section>

          {/* Watch/Read tracking */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-violet-500/10 text-violet-800">
                  <Eye size={16} />
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">
                      Watch &amp; Read tracking
                    </h3>
                    <span
                      className={cn(
                        'chip px-2 py-0.5 text-[9.5px]',
                        tracking?.state === 'enabled'
                          ? 'border-emerald-700/30 bg-emerald-600/10 text-emerald-800'
                          : tracking?.state === 'disabled'
                            ? 'border-amber-700/35 bg-amber-500/15 text-amber-900'
                            : 'border-ink/20 bg-paper-100 text-ink-600',
                      )}
                    >
                      {tracking?.state === 'enabled'
                        ? 'Enabled'
                        : tracking?.state === 'disabled'
                          ? 'Installed, turned off'
                          : tracking?.state === 'unset'
                            ? 'Not set up'
                            : 'Not installed'}
                    </span>
                  </div>
                  <p className="mt-1 max-w-lg text-[11.5px] leading-relaxed text-ink-500">
                    Opens an app-managed browser window at your next episode or chapter, with the site’s real
                    player/reader, built-in ad &amp; tracker blocking and automatic progress updates you can undo.
                    Optional — disabling keeps your links and data; removing deletes everything this feature added.
                  </p>
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {tracking?.state === 'enabled' ? (
                  <button
                    type="button"
                    onClick={() => handleTrackingAction('disable')}
                    disabled={Boolean(trackingAction)}
                    className="btn-ghost h-10 px-4 text-[12.5px]"
                  >
                    {trackingAction === 'disable' ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <PowerOff size={14} />
                    )}
                    Disable
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => handleTrackingAction('enable')}
                    disabled={Boolean(trackingAction) || tracking?.browser_available === false}
                    title={
                      tracking?.browser_available === false
                        ? 'Microsoft Edge WebView2 and the optional pywebview component are required.'
                        : 'Enable watch/read tracking'
                    }
                    className="btn-primary h-10 px-4 text-[12.5px]"
                  >
                    {trackingAction === 'enable' ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <Power size={14} />
                    )}
                    Enable tracking
                  </button>
                )}
                {(tracking?.state === 'enabled' || tracking?.state === 'disabled') && (
                  <button
                    type="button"
                    onClick={() => setConfirmRemoveTracking(true)}
                    disabled={Boolean(trackingAction)}
                    className="btn-ghost h-10 px-3.5 text-[12.5px] text-rose-700 hover:border-rose-700 hover:bg-rose-50 hover:text-rose-800"
                  >
                    <Trash2 size={14} />
                    Remove
                  </button>
                )}
              </div>
            </div>

            <div className="mt-3.5 grid gap-2 sm:grid-cols-3">
              <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 px-3 py-2">
                <div className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                  Sources
                </div>
                <div className="mt-1 text-[11.5px] font-semibold text-ink-800">
                  {(tracking?.sources || [])
                    .map((source) => `${source.media_type === 'ANIME' ? 'Anime' : 'Manga'}: ${source.label}`)
                    .join(' · ') || 'Anime: AnimePahe · Manga: Weeb Central'}
                </div>
              </div>
              <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 px-3 py-2">
                <div className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                  Browser
                </div>
                <div className="mt-1 text-[11.5px] font-semibold text-ink-800">
                  {tracking?.browser_label || 'Microsoft Edge WebView2'}
                </div>
              </div>
              <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 px-3 py-2">
                <div className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                  Space used
                </div>
                <div className="mt-1 text-[11.5px] font-semibold text-ink-800">
                  {tracking?.storage_bytes > 0
                    ? `${tracking.storage_mb < 0.1 ? '< 0.1' : tracking.storage_mb.toFixed(1)} MB`
                    : '0 MB'}
                  {tracking?.state === 'unset' || tracking?.state === 'not_installed'
                    ? ' — nothing downloaded yet'
                    : ' — profile + ad filters'}
                </div>
              </div>
            </div>

            {tracking?.browser_available === false && (
              <p className="mt-3 rounded-xl border-[1.5px] border-amber-700/35 bg-amber-100/70 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-amber-950">
                Watch/Read tracking needs Microsoft Edge WebView2 and the optional pywebview component. Run the
                installed Windows desktop build (or install <code className="font-mono">pywebview</code> in the
                backend environment) to enable it.
              </p>
            )}

            {tracking?.state !== 'unset' && tracking?.state !== 'not_installed' && (
              <p className="mt-3 flex items-start gap-2 rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-3.5 py-2.5 text-[11px] leading-relaxed text-ink-600">
                <ShieldCheck size={13} className="mt-0.5 shrink-0 text-emerald-700" />
                <span>
                  Ad blocking uses EasyList + EasyPrivacy domain rules with player/reader hosts excluded. Synced
                  browser storage is limited to the managed window. If you click Watch/Read and close right away,
                  that unit may count; fix it with the normal progress controls or Undo.
                </span>
              </p>
            )}

            {confirmRemoveTracking && (
              <div className="mt-3.5 rounded-xl border-[1.5px] border-rose-700/35 bg-rose-100/70 p-3.5 text-rose-950">
                <p className="text-[12px] font-semibold">Remove watch/read tracking?</p>
                <p className="mt-1 text-[11.5px] leading-relaxed">
                  This closes the managed window and deletes the browser profile, downloaded filter cache, saved
                  site links and tracking history. Your list, ranks, notes and progress are kept.
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleTrackingAction('uninstall')}
                    disabled={Boolean(trackingAction)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl border-[1.5px] border-rose-800/50 bg-rose-700 px-3.5 text-[12px] font-semibold text-white transition-colors hover:bg-rose-800 disabled:opacity-50"
                  >
                    {trackingAction === 'uninstall' ? (
                      <Loader2 size={13} className="animate-spin" />
                    ) : (
                      <Trash2 size={13} />
                    )}
                    Remove everything
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmRemoveTracking(false)}
                    disabled={Boolean(trackingAction)}
                    className="btn-ghost h-9 px-3.5 text-[12px]"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {trackingError && (
              <div
                role="alert"
                className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {trackingError}
              </div>
            )}
          </section>

          {/* Phone tracking (Firefox Android extension) */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-sky-500/10 text-sky-800">
                  <Smartphone size={16} />
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">
                      Phone tracking
                    </h3>
                    <span
                      className={cn(
                        'chip px-2 py-0.5 text-[9.5px]',
                        mobile?.running
                          ? 'border-emerald-700/30 bg-emerald-600/10 text-emerald-800'
                          : mobile?.preference_enabled
                            ? 'border-amber-700/35 bg-amber-500/15 text-amber-900'
                            : 'border-ink/20 bg-paper-100 text-ink-600',
                      )}
                    >
                      {mobile?.running
                        ? 'Listening'
                        : mobile?.preference_enabled
                          ? 'Turned on, not listening'
                          : 'Off'}
                    </span>
                  </div>
                  <p className="mt-1 max-w-lg text-[11.5px] leading-relaxed text-ink-500">
                    Optional Firefox on Android extension for tracking AnimePahe episodes and Weeb Central
                    chapters on your phone. It sends observations to this PC only; matching, progress,
                    undo and season handling use the same tracker as the managed browser. Your phone
                    must be able to reach this PC.
                  </p>
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {mobile?.preference_enabled ? (
                  <button
                    type="button"
                    onClick={() => handleMobileToggle(false)}
                    disabled={Boolean(mobileBusy)}
                    className="btn-ghost h-10 px-4 text-[12.5px]"
                  >
                    {mobileBusy === 'disable' ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <PowerOff size={14} />
                    )}
                    Turn off
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => handleMobileToggle(true)}
                    disabled={Boolean(mobileBusy) || tracking?.state !== 'enabled'}
                    title={
                      tracking?.state !== 'enabled'
                        ? 'Turn on Watch/Read tracking first.'
                        : 'Enable the phone tracking listener'
                    }
                    className="btn-primary h-10 px-4 text-[12.5px]"
                  >
                    {mobileBusy === 'enable' ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <Smartphone size={14} />
                    )}
                    Enable phone tracking
                  </button>
                )}
              </div>
            </div>

            {tracking?.state !== 'enabled' && !mobile?.preference_enabled && (
              <p className="mt-3 rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-ink-600">
                Turn on Watch &amp; Read tracking above first. Phone tracking uses the same matching and
                progress engine.
              </p>
            )}

            {mobile?.error && (
              <p
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border-[1.5px] border-amber-700/35 bg-amber-100/70 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-amber-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-amber-700" />
                {mobile.error}
              </p>
            )}

            {mobile?.preference_enabled && (
              <div className="mt-3.5 grid gap-3 lg:grid-cols-2">
                <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 p-3.5 lg:col-span-2">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <div className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                      Desktop address for the phone
                    </div>
                    <span className="text-[10.5px] text-ink-500">
                      Port {mobile.port}
                      {mobile.running ? ' · listener running' : ' · listener stopped'}
                    </span>
                  </div>
                  {(mobile.urls || []).length > 0 ? (
                    <ul className="mt-2 grid gap-1.5">
                      {(mobile.urls || []).map((item) => (
                        <li
                          key={item.url}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ink/12 bg-paper-50 px-2.5 py-1.5"
                        >
                          <code className="break-all font-mono text-[11px] font-semibold text-ink-800">
                            {item.url}
                          </code>
                          <span className="text-[10px] font-medium text-ink-500">{item.label}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-2 text-[11.5px] text-ink-500">No usable address was found yet.</p>
                  )}
                  <p className="mt-2 text-[11px] leading-relaxed text-ink-600">
                    Use a Tailscale address (<code className="font-mono text-[10px]">100.x.x.x</code> or
                    your <code className="font-mono text-[10px]">*.ts.net</code> name) when the phone is
                    away from home. Plain local-network HTTP is only for a trusted home Wi-Fi.
                  </p>
                </div>

                <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 p-3.5">
                  <div className="flex items-center gap-1.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                    <KeyRound size={12} />
                    Pair a phone
                  </div>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-600">
                    Install the Anime Tracker phone extension in Firefox on Android, open its options,
                    enter one of the addresses above and this one-time code.
                  </p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={handleCreatePairing}
                      disabled={Boolean(mobileBusy) || !mobile.running}
                      title={
                        mobile.running
                          ? 'Create a one-time pairing code'
                          : 'The listener is not running right now.'
                      }
                      className="btn-soft h-9 px-3.5 text-[12px]"
                    >
                      {mobileBusy === 'pair' ? (
                        <Loader2 size={13} className="animate-spin" />
                      ) : (
                        <KeyRound size={13} />
                      )}
                      Generate pairing code
                    </button>
                    {pairing && (
                      <div className="flex flex-wrap items-baseline gap-2">
                        <code className="rounded-lg border-[1.5px] border-ink/25 bg-paper-50 px-2.5 py-1 font-mono text-[16px] font-bold tracking-[0.12em] text-ink">
                          {pairing.code}
                        </code>
                        <span className="text-[10.5px] text-ink-500">
                          one-time · expires {formatLocalTime(pairing.expires_at)}
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                <div className="rounded-xl border-[1.5px] border-ink/12 bg-paper-100/70 p-3.5">
                  <div className="font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] text-ink-500">
                    Paired phones ({(mobile.devices || []).length})
                  </div>
                  {(mobile.devices || []).length > 0 ? (
                    <ul className="mt-2 grid gap-2">
                      {(mobile.devices || []).map((device) => (
                        <li
                          key={device.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ink/12 bg-paper-50 px-2.5 py-2"
                        >
                          <div className="min-w-0">
                            <div className="truncate text-[12px] font-semibold text-ink-800">
                              {device.name || 'Android phone'}
                            </div>
                            <div className="text-[10px] text-ink-500">
                              Paired {formatLocalTime(device.created_at)} · last seen{' '}
                              {formatLocalTime(device.last_seen_at)}
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleRevokeDevice(device.id, device.name)}
                            disabled={Boolean(mobileBusy)}
                            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border-[1.5px] border-rose-700/35 bg-rose-50 px-2.5 text-[11px] font-semibold text-rose-800 transition-colors hover:bg-rose-100 disabled:opacity-50"
                          >
                            {mobileBusy === `revoke:${device.id}` ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <Trash2 size={12} />
                            )}
                            Unpair
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1.5 text-[11.5px] text-ink-500">
                      No phones paired yet. Pairing codes are single-use, hashed in the database and
                      expire after 10 minutes.
                    </p>
                  )}
                </div>

                <p className="flex items-start gap-2 rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-3.5 py-2.5 text-[11px] leading-relaxed text-ink-600 lg:col-span-2">
                  <ShieldCheck size={13} className="mt-0.5 shrink-0 text-emerald-700" />
                  <span>
                    The phone API runs on its own port, requires a revocable per-device bearer token
                    (stored hashed on this PC), rejects public Host/Origin requests and does not expose
                    the desktop app API. Removing Watch &amp; Read tracking also deletes phone pairings
                    and queued event history while keeping your list and progress.
                  </span>
                </p>
              </div>
            )}

            {mobileError && (
              <div
                role="alert"
                className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {mobileError}
              </div>
            )}
          </section>

          {/* AI models */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-brand-50 text-brand-700">
                  <HardDriveDownload size={16} />
                </span>
                <div>
                  <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">AI models</h3>
                  <p className="mt-1 max-w-md text-[11.5px] leading-relaxed text-ink-500">
                    Install Small (Qwen 3.5 4B), Medium (Qwen 3.5 9B) or Large (Gemma 4 12B) with one click, or switch
                    the active model. Downloads run in the background — no terminal needed.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  onClose?.()
                  onOpenModels?.()
                }}
                className="btn-ghost h-10 shrink-0 px-4 text-[12.5px]"
              >
                <HardDriveDownload size={14} />
                Manage models
              </button>
            </div>
          </section>

          {/* AniList */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-sky-500/10 text-sky-800">
                  <RefreshCw size={16} />
                </span>
                <div>
                  <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">AniList data</h3>
                  <p className="mt-1 max-w-md text-[11.5px] leading-relaxed text-ink-500">
                    Re-fetch cover art, release status, episode/chapter counts and air times for every title linked
                    to AniList. Your ranks, progress and notes are never touched.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={handleSync}
                disabled={syncing}
                className="btn-ghost h-10 shrink-0 px-4 text-[12.5px]"
              >
                {syncing ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
                {syncing ? 'Refreshing…' : 'Refresh AniList Data'}
              </button>
            </div>

            {syncError && (
              <div
                role="alert"
                className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {syncError}
              </div>
            )}
            {syncResult && (
              <div className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-emerald-700/30 bg-emerald-600/10 px-3.5 py-2.5 text-[12px] leading-relaxed text-emerald-900">
                <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-emerald-700" />
                <span>
                  {syncResult.message}
                  {syncResult.total > 0 && (
                    <span className="mt-0.5 block font-mono text-[10.5px] text-emerald-800/80">
                      {syncResult.updated} updated · {syncResult.failed} failed · {syncResult.total} linked total
                    </span>
                  )}
                </span>
              </div>
            )}
          </section>

          {/* Backup */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-emerald-600/10 text-emerald-800">
                  <DatabaseBackup size={16} />
                </span>
                <div>
                  <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">Backup &amp; export</h3>
                  <p className="mt-1 max-w-md text-[11.5px] leading-relaxed text-ink-500">
                    Download a portable JSON snapshot of your ranked list, notes, chat history, cached
                    recommendations and settings. Nothing is uploaded anywhere.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={handleExport}
                disabled={exporting}
                className="btn-soft h-10 shrink-0 px-4 text-[12.5px]"
              >
                {exporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                {exporting ? 'Preparing…' : 'Export JSON backup'}
              </button>
            </div>
            {exportError && (
              <div
                role="alert"
                className="mt-3.5 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-950"
              >
                <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
                {exportError}
              </div>
            )}
            <div className="mt-4 flex items-start gap-2 rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-3.5 py-2.5 text-[11px] leading-relaxed text-ink-600">
              <HardDriveDownload size={13} className="mt-0.5 shrink-0 text-ink-500" />
              <span>
                Your live database is <code className="rounded border border-ink/15 bg-paper-50 px-1 font-mono text-[10px] text-ink-800">tracker.db</code> in
                your app data folder
                {health?.database_path ? (
                  <>
                    {' '}
                    (<code className="break-all font-mono text-[10px] text-ink-800">{health.database_path}</code>)
                  </>
                ) : (
                  ' (on Windows: %LOCALAPPDATA%\\AnimeTracker)'
                )}
                . Updates and reinstalls keep it. The JSON export is perfect for safekeeping or moving to another PC.
              </span>
            </div>
          </section>

          {/* Updates */}
          <section className="rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 p-4 shadow-card sm:p-5">
            <div className="flex flex-col gap-3.5 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-brand-50 text-brand-700">
                  <ArrowUpCircle size={16} />
                </span>
                <div>
                  <h3 className="font-display text-[15px] font-bold tracking-tight text-ink">Updates</h3>
                  <p className="mt-1 max-w-md text-[11.5px] leading-relaxed text-ink-500">
                    You&apos;re running{' '}
                    <span className="font-semibold text-ink-800">
                      Anime Tracker v{health?.version || updateInfo?.current_version || '…'}
                    </span>
                    {health?.packaged ? ' (installed desktop app)' : ''}. New versions are announced in a banner
                    in the app and can install with one click &amp; restart, keeping your list and settings.
                  </p>
                  {updateInfo?.error && (
                    <div
                      role="alert"
                      className="mt-2.5 flex items-start gap-2 rounded-xl border-[1.5px] border-amber-700/35 bg-amber-100/70 px-3 py-2 text-[11.5px] leading-relaxed text-amber-950"
                    >
                      <AlertCircle size={13} className="mt-0.5 shrink-0 text-amber-700" />
                      {updateInfo.error}
                    </div>
                  )}
                  {updateInfo && !updateInfo.error && updateInfo.update_available && updateInfo.latest_version && (
                    <div className="mt-2.5 flex items-start gap-2 rounded-xl border-[1.5px] border-brand-600/40 bg-brand-50 px-3 py-2 text-[11.5px] leading-relaxed text-brand-900">
                      <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-brand-600" />
                      <span>
                        <span className="font-semibold">v{updateInfo.latest_version} is available.</span>{' '}
                        {updateInfo.can_self_update
                          ? 'Install it with one click — Anime Tracker restarts automatically.'
                          : 'Download the installer from the GitHub release page.'}
                      </span>
                    </div>
                  )}
                  {updateInfo && !updateInfo.error && !updateInfo.update_available && updateInfo.latest_version && (
                    <div className="mt-2.5 flex items-center gap-2 text-[11.5px] font-medium text-emerald-800">
                      <CheckCircle2 size={13} className="shrink-0 text-emerald-700" />
                      You&apos;re on the latest version.
                    </div>
                  )}
                </div>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {updateInfo?.update_available && updateInfo.latest_version && (
                  <button
                    type="button"
                    onClick={() => {
                      onClose?.()
                      onOpenUpdateModal?.()
                    }}
                    className="btn-primary h-10 px-4 text-[12.5px]"
                  >
                    <ArrowUpCircle size={14} />
                    Update to v{updateInfo.latest_version}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onCheckUpdates?.(true)}
                  disabled={checkingUpdate}
                  className="btn-ghost h-10 px-4 text-[12.5px]"
                >
                  {checkingUpdate ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <RefreshCw size={14} />
                  )}
                  {checkingUpdate ? 'Checking…' : 'Check for updates'}
                </button>
              </div>
            </div>
          </section>

          <div className="flex items-start gap-2 rounded-xl border border-dashed border-ink/15 px-3.5 py-2.5 text-[11px] leading-relaxed text-ink-500">
            <ShieldCheck size={13} className="mt-0.5 shrink-0 text-emerald-700" />
            <span>
              Local-first by design: chat, rankings and notes are stored on this PC. Only AniList cover images,
              metadata queries and update checks to GitHub (for the public release feed) leave the machine.
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}
