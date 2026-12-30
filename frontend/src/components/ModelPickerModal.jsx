import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Cpu,
  Download,
  HardDrive,
  Loader2,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react'
import { api } from '../api'
import { cn } from '../lib/format'

const GIB = 1024 ** 3

function formatGB(bytes) {
  const value = Number(bytes) || 0
  if (value <= 0) return '0 MB'
  if (value >= GIB) return `${(value / GIB).toFixed(1)} GB`
  return `${Math.max(1, Math.round(value / (1024 * 1024)))} MB`
}

function tierLabel(catalog, id) {
  return catalog?.models?.find((item) => item.id === id)?.tier || ''
}

function ModelCard({
  entry,
  catalog,
  activeModel,
  onboarding,
  pulling,
  pullError,
  usingModel,
  anyBusy,
  onInstall,
  onUse,
  onCancel,
}) {
  const installed = entry.installed === true
  const recommended = catalog?.hardware?.recommended_tier === entry.id
  const isPulling = pulling?.model === entry.model
  const isUsing = usingModel === entry.model
  const isActive = installed && activeModel === entry.model
  const sizeText = `${Number(entry.size_gb || 0).toFixed(1)} GB`
  const percent = Math.max(0, Math.min(100, Number(pulling?.percent ?? 0)))
  const showError = pullError?.model === entry.model

  return (
    <div
      className={cn(
        'flex flex-col rounded-2xl border-[1.5px] bg-paper-50 p-4 shadow-card transition-colors',
        recommended ? 'border-brand-600 shadow-[4px_4px_0_0_rgba(207,69,43,0.3)]' : 'border-ink/20',
        isPulling && 'border-brand-600 bg-brand-50',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={cn(
                'inline-flex items-center rounded-md border-[1.5px] px-2 py-0.5 font-mono text-[9.5px] font-semibold uppercase tracking-wider',
                entry.id === 'small' && 'border-sky-700/30 bg-sky-500/10 text-sky-800',
                entry.id === 'medium' && 'border-brand-600/40 bg-brand-500/10 text-brand-800',
                entry.id === 'large' && 'border-indigo-700/30 bg-indigo-500/10 text-indigo-800',
              )}
            >
              {entry.tier}
            </span>
            {recommended && (
              <span className="inline-flex items-center gap-1 rounded-md border-[1.5px] border-emerald-700/35 bg-emerald-600/10 px-2 py-0.5 font-mono text-[9.5px] font-semibold uppercase tracking-wider text-emerald-800">
                <Sparkles size={10} />
                Recommended
              </span>
            )}
          </div>
          <h3 className="mt-2.5 font-display text-[17px] font-extrabold leading-tight tracking-tight text-ink">
            {entry.name}
          </h3>
          <p className="mt-0.5 text-[11.5px] font-semibold text-brand-700">{entry.tagline}</p>
        </div>
        <span
          className={cn(
            'flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border-[1.5px]',
            recommended
              ? 'border-ink bg-brand-500 text-paper-50 shadow-seal'
              : 'border-ink/20 bg-paper-100 text-brand-700',
          )}
        >
          <Cpu size={16} />
        </span>
      </div>

      <p className="mt-3 flex-1 text-[12px] leading-relaxed text-ink-600">{entry.description}</p>

      <div className="mt-3.5 space-y-1.5 border-t border-dashed border-ink/15 pt-3 font-mono text-[10px] text-ink-500">
        <div className="flex items-center gap-1.5">
          <HardDrive size={12} className="shrink-0 text-ink-500" />
          <span>
            <span className="font-semibold text-ink-800">{sizeText}</span> download · {entry.model}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 shrink-0 rounded-sm bg-brand-500" />
          <span>Best with {entry.requirements}</span>
        </div>
      </div>

      <div className="mt-4">
        {isPulling ? (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="truncate font-semibold text-brand-800">
                {pulling.status || 'Downloading…'}
              </span>
              <span className="shrink-0 font-mono tabular-nums text-ink-600">
                {typeof pulling.percent === 'number' ? `${percent.toFixed(0)}%` : ''}
              </span>
            </div>
            <div className="h-2.5 overflow-hidden rounded-md border-[1.5px] border-ink/25 bg-paper-100 p-[1.5px]">
              <div
                className="h-full rounded-sm bg-brand-500 transition-[width] duration-300"
                style={{ width: `${percent}%` }}
              />
            </div>
            <div className="flex items-center justify-between gap-2 font-mono text-[10px] text-ink-500">
              <span className="tabular-nums">
                {formatGB(pulling.completed)} / {formatGB(pulling.total || Math.round(Number(entry.size_gb || 0) * GIB))}
              </span>
              <button
                type="button"
                onClick={onCancel}
                className="rounded-md px-1.5 py-0.5 font-semibold text-ink-500 transition-colors hover:bg-paper-200 hover:text-ink"
              >
                Cancel
              </button>
            </div>
          </div>
        ) : installed ? (
          <button
            type="button"
            onClick={() => onUse(entry)}
            disabled={isActive || anyBusy || Boolean(usingModel)}
            className={cn(
              'flex h-9 w-full items-center justify-center gap-1.5 rounded-xl text-[12px] font-semibold transition-all',
              isActive
                ? 'cursor-default border-[1.5px] border-emerald-700/30 bg-emerald-600/10 text-emerald-800'
                : 'btn-primary',
            )}
          >
            {isUsing ? (
              <>
                <Loader2 size={13} className="animate-spin" />
                Preparing…
              </>
            ) : isActive ? (
              <>
                <Check size={13} strokeWidth={2.6} />
                In use
              </>
            ) : (
              'Use this model'
            )}
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onInstall(entry)}
            disabled={anyBusy || Boolean(pulling)}
            className="btn-soft flex h-9 w-full items-center justify-center gap-1.5 text-[12px]"
          >
            {anyBusy && !isPulling ? (
              <Loader2 size={13} className="animate-spin" />
            ) : (
              <Download size={13} />
            )}
            Install · {sizeText}
          </button>
        )}

        {showError && (
          <div
            role="alert"
            className="mt-2.5 flex items-start gap-1.5 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-2.5 py-2 text-[11px] leading-relaxed text-rose-950"
          >
            <AlertCircle size={13} className="mt-0.5 shrink-0 text-rose-700" />
            <span>{pullError.message}</span>
          </div>
        )}
      </div>
    </div>
  )
}

export default function ModelPickerModal({
  open,
  mode = 'manage',
  catalog,
  activeModel,
  onRefreshCatalog,
  onUseModel,
  onSkip,
  onClose,
  notify,
}) {
  const onboarding = mode === 'onboarding'
  const [pulling, setPulling] = useState(null)
  const [pullError, setPullError] = useState(null)
  const [usingModel, setUsingModel] = useState(null)
  const [useError, setUseError] = useState(null)
  const [startingOllama, setStartingOllama] = useState(false)
  const [checking, setChecking] = useState(false)
  const [offlineSeconds, setOfflineSeconds] = useState(0)
  const abortRef = useRef(null)
  const autoStartRef = useRef(false)
  const panelRef = useRef(null)

  const handleStartOllama = useCallback(async () => {
    if (startingOllama) return
    setStartingOllama(true)
    try {
      const result = await api.startOllama()
      await onRefreshCatalog?.({ silent: true })
      if (!result?.online) {
        notify?.(result?.error || 'Ollama is still starting up. Give it a few seconds and check again.', 'info')
      }
    } catch (err) {
      notify?.(err?.message || 'Could not start Ollama.', 'error')
    } finally {
      setStartingOllama(false)
    }
  }, [notify, onRefreshCatalog, startingOllama])

  const handleCheckAgain = useCallback(async () => {
    if (checking) return
    setChecking(true)
    try {
      await onRefreshCatalog?.({ silent: true })
    } finally {
      setChecking(false)
    }
  }, [checking, onRefreshCatalog])

  // Reset transient state whenever the modal is (re)opened.
  useEffect(() => {
    if (!open) return
    setPulling(null)
    setPullError(null)
    setUsingModel(null)
    setUseError(null)
    setStartingOllama(false)
    setChecking(false)
    setOfflineSeconds(0)
    autoStartRef.current = false
    onRefreshCatalog?.({ silent: true })
    const focusTimer = window.setTimeout(() => panelRef.current?.focus(), 40)
    return () => window.clearTimeout(focusTimer)
  }, [open, onRefreshCatalog])

  // While Ollama is offline, quietly retry discovery and try to start it once.
  useEffect(() => {
    if (!open || !catalog || catalog.ollama_online) return undefined
    if (!autoStartRef.current) {
      autoStartRef.current = true
      handleStartOllama()
    }
    const retryTimer = window.setInterval(() => {
      if (!document.hidden) onRefreshCatalog?.({ silent: true })
    }, 2500)
    const tickTimer = window.setInterval(() => setOfflineSeconds((sec) => sec + 1), 1000)
    return () => {
      window.clearInterval(retryTimer)
      window.clearInterval(tickTimer)
    }
  }, [open, catalog, handleStartOllama, onRefreshCatalog])

  // Abort an in-flight download if the component unmounts.
  useEffect(() => () => abortRef.current?.abort(), [])

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      if (pulling) {
        abortRef.current?.abort()
        return
      }
      if (onboarding) onSkip?.()
      else onClose?.()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, pulling, onboarding, onSkip, onClose])

  const handleCancelPull = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  const handleInstall = useCallback(
    async (entry) => {
      if (pulling || !entry?.model) return
      setPullError(null)
      setUseError(null)
      const controller = new AbortController()
      abortRef.current = controller
      const estimatedTotal = Math.round(Number(entry.size_gb || 0) * GIB)
      setPulling({
        model: entry.model,
        percent: 0,
        completed: 0,
        total: estimatedTotal,
        status: `Starting download of ${entry.name}…`,
      })

      let completed = false
      let failure = null
      try {
        await api.pullModel({
          model: entry.model,
          signal: controller.signal,
          onEvent: (event) => {
            if (event.type === 'progress') {
              setPulling((prev) =>
                prev && prev.model === entry.model
                  ? {
                      ...prev,
                      percent: typeof event.percent === 'number' ? event.percent : prev.percent,
                      completed: Number(event.completed ?? prev.completed) || 0,
                      total: Number(event.total ?? prev.total) || prev.total,
                      status: event.status || prev.status,
                    }
                  : prev,
              )
            } else if (event.type === 'done') {
              completed = true
            } else if (event.type === 'error') {
              failure = event.message || `Could not download ${entry.name}.`
            }
          },
        })
      } catch (err) {
        if (err?.name === 'AbortError') {
          notify?.('Model download cancelled.', 'info')
        } else {
          failure = err?.message || `Could not download ${entry.name}.`
        }
      } finally {
        if (abortRef.current === controller) abortRef.current = null
        setPulling(null)
      }

      if (failure && !controller.signal.aborted) {
        setPullError({ model: entry.model, message: failure })
        return
      }
      if (!completed || controller.signal.aborted) return

      notify?.(`${entry.name} installed.`, 'success')
      await onRefreshCatalog?.({ silent: true })

      if (onboarding) {
        setUsingModel(entry.model)
        setUseError(null)
        try {
          const result = await onUseModel?.(entry, { suggestedCtx: true })
          if (result && result.ok === false) {
            setUseError({ model: entry.model, message: result.message || 'Could not select that model.' })
          }
        } finally {
          setUsingModel(null)
        }
      }
    },
    [notify, onboarding, onRefreshCatalog, onUseModel, pulling],
  )

  const handleUse = useCallback(
    async (entry) => {
      if (usingModel) return
      setUseError(null)
      setUsingModel(entry.model)
      try {
        const result = await onUseModel?.(entry, { suggestedCtx: onboarding })
        if (result && result.ok === false) {
          setUseError({ model: entry.model, message: result.message || 'Could not select that model.' })
        }
      } finally {
        setUsingModel(null)
      }
    },
    [onUseModel, onboarding, usingModel],
  )

  const recommendedName = useMemo(() => {
    const tier = catalog?.hardware?.recommended_tier
    if (!tier) return null
    const entry = catalog?.models?.find((item) => item.id === tier)
    return entry ? `${entry.tier} · ${entry.name}` : null
  }, [catalog])

  if (!open) return null

  const online = catalog?.ollama_online === true
  const hardware = catalog?.hardware
  const anyBusy = Boolean(usingModel)
  const offlineSlow = offlineSeconds >= 4

  return (
    <div
      className="fixed inset-0 z-[85] flex items-end justify-center overflow-y-auto bg-ink-950/70 p-0 backdrop-blur-sm sm:items-center sm:p-6"
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget || pulling) return
        if (onboarding) onSkip?.()
        else onClose?.()
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="model-picker-title"
        className="relative my-0 w-full max-w-3xl animate-fade-up rounded-t-2xl border-2 border-ink bg-paper-50 shadow-float outline-none sm:my-auto sm:rounded-2xl"
      >
        <div className="flex items-start justify-between gap-3 border-b-[1.5px] border-ink/10 px-5 py-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            {onboarding ? (
              <span className="seal h-11 w-11 -rotate-2">
                <Sparkles size={19} strokeWidth={2.2} />
              </span>
            ) : (
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border-[1.5px] border-ink bg-ink text-paper-50 shadow-seal">
                <Cpu size={18} />
              </span>
            )}
            <div className="min-w-0">
              <h2
                id="model-picker-title"
                className="font-display text-[20px] font-extrabold tracking-tight text-ink"
              >
                {onboarding ? 'Welcome to Anime Tracker' : 'AI models'}
              </h2>
              <p className="mt-0.5 text-[12px] leading-relaxed text-ink-500">
                {onboarding
                  ? 'Pick an AI model for chat and recommendations. It runs 100% locally on this PC.'
                  : 'Install or switch the local Ollama model. One click — no terminal needed.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => (onboarding ? onSkip?.() : onClose?.())}
            disabled={Boolean(pulling)}
            className="icon-btn disabled:cursor-not-allowed disabled:opacity-40"
            aria-label={onboarding ? 'Decide later' : 'Close'}
          >
            <X size={17} />
          </button>
        </div>

        <div className="max-h-[calc(100vh-150px)] space-y-4 overflow-y-auto p-5 sm:max-h-[calc(100vh-190px)] sm:p-6">
          {!catalog ? (
            <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-4 py-12 text-center">
              <Loader2 size={22} className="animate-spin text-brand-600" />
              <div className="font-display text-[14px] font-bold text-ink">Checking your local AI engine…</div>
            </div>
          ) : (
            <>
              {hardware?.detected && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-xl border-[1.5px] border-ink/15 bg-paper-100 px-3.5 py-2.5 font-mono text-[10.5px] text-ink-600">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-ink-800">
                    <Cpu size={12} className="text-brand-600" />
                    {hardware.gpu_name ? (
                      <span className="max-w-[240px] truncate" title={hardware.gpu_name}>
                        {hardware.gpu_name}
                      </span>
                    ) : (
                      'CPU inference'
                    )}
                  </span>
                  {hardware.vram_gb ? <span>{hardware.vram_gb} GB VRAM</span> : null}
                  {hardware.ram_gb ? <span>{hardware.ram_gb} GB RAM</span> : null}
                  {recommendedName && (
                    <span className="ml-auto rounded-md border-[1.5px] border-emerald-700/30 bg-emerald-600/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                      Recommended for you: {recommendedName}
                    </span>
                  )}
                </div>
              )}

              {!online ? (
                <div className="rounded-2xl border-[1.5px] border-amber-700/40 bg-amber-100/60 p-5">
                  <div className="flex items-center gap-2.5 font-display text-[15px] font-bold text-amber-950">
                    {startingOllama || !offlineSlow ? (
                      <Loader2 size={16} className="animate-spin text-amber-700" />
                    ) : (
                      <AlertCircle size={16} className="text-amber-700" />
                    )}
                    {startingOllama || !offlineSlow
                      ? 'Starting the local AI engine…'
                      : 'The local AI engine (Ollama) is not responding'}
                  </div>
                  <p className="mt-2 text-[12px] leading-relaxed text-amber-950/80">
                    {startingOllama || !offlineSlow
                      ? 'This usually takes just a few seconds. Hold tight — the model choices will appear as soon as Ollama is ready.'
                      : catalog.ollama_error ||
                        'Anime Tracker can start Ollama for you. If it still does not respond, re-run the Anime Tracker installer or install Ollama from ollama.com.'}
                  </p>
                  {offlineSlow && (
                    <div className="mt-3.5 flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={handleStartOllama}
                        disabled={startingOllama}
                        className="btn-primary h-9 px-3.5 text-[12px]"
                      >
                        {startingOllama ? (
                          <Loader2 size={13} className="animate-spin" />
                        ) : (
                          <Sparkles size={13} />
                        )}
                        Start Ollama
                      </button>
                      <button
                        type="button"
                        onClick={handleCheckAgain}
                        disabled={checking}
                        className="btn-ghost h-9 px-3.5 text-[12px]"
                      >
                        <RefreshCw size={13} className={cn(checking && 'animate-spin')} />
                        Check again
                      </button>
                    </div>
                  )}
                  {onboarding && (
                    <p className="mt-3 text-[11px] leading-relaxed text-amber-950/70">
                      You can also skip this for now — your ranked list, Status and AniList search work without AI.
                    </p>
                  )}
                </div>
              ) : (
                <>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {catalog.models.map((entry) => (
                      <ModelCard
                        key={entry.id}
                        entry={entry}
                        catalog={catalog}
                        activeModel={activeModel}
                        onboarding={onboarding}
                        pulling={pulling}
                        pullError={pullError || useError}
                        usingModel={usingModel}
                        anyBusy={anyBusy}
                        onInstall={handleInstall}
                        onUse={handleUse}
                        onCancel={handleCancelPull}
                      />
                    ))}
                  </div>
                  <p className="text-[11px] leading-relaxed text-ink-500">
                    {pulling
                      ? 'Keep Anime Tracker open while the model downloads. You can cancel and install it later — already-downloaded layers are kept.'
                      : 'Models are stored locally by Ollama. Anything you install is available offline afterwards, and you can switch models at any time from the model menu.'}
                  </p>
                </>
              )}
            </>
          )}
        </div>

        <div className="flex flex-col-reverse items-stretch gap-2 rounded-b-2xl border-t-[1.5px] border-ink/10 bg-paper-100 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <span className="inline-flex items-center justify-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-ink-500 sm:justify-start">
            <CheckCircle2 size={12} className="text-emerald-700" />
            Private by design · nothing is uploaded
          </span>
          {onboarding ? (
            <button
              type="button"
              onClick={onSkip}
              className="btn-ghost h-9 justify-center px-4 text-[12px]"
            >
              Decide later
            </button>
          ) : (
            <button type="button" onClick={onClose} className="btn-ghost h-9 justify-center px-4 text-[12px]">
              Done
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
