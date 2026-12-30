import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowUpCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react'
import { api } from '../api'
import Markdown from './Markdown'

function formatMB(bytes) {
  const value = Number(bytes) || 0
  if (value <= 0) return ''
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(2)} GB`
  return `${Math.round(value / (1024 * 1024))} MB`
}

export default function UpdateModal({ open, info, health, onClose }) {
  const [phase, setPhase] = useState('idle') // idle | installing | restarting | error | done
  const [progress, setProgress] = useState({ percent: 0, completed: 0, total: 0, status: '' })
  const [error, setError] = useState(null)
  const abortRef = useRef(null)
  const panelRef = useRef(null)

  const busy = phase === 'installing' || phase === 'restarting'

  useEffect(() => {
    if (!open) return
    setPhase('idle')
    setError(null)
    setProgress({ percent: 0, completed: 0, total: 0, status: '' })
    const timer = window.setTimeout(() => panelRef.current?.focus(), 40)
    return () => window.clearTimeout(timer)
  }, [open, info?.latest_version])

  useEffect(
    () => () => {
      abortRef.current?.abort()
    },
    [],
  )

  const handleClose = useCallback(() => {
    if (busy) return
    onClose?.()
  }, [busy, onClose])

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !busy) onClose?.()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, busy, onClose])

  const handleInstall = useCallback(async () => {
    if (busy) return
    setPhase('installing')
    setError(null)
    setProgress({
      percent: 0,
      completed: 0,
      total: Number(info?.asset_size) || 0,
      status: `Downloading Anime Tracker ${info?.latest_version || ''}…`,
    })
    const controller = new AbortController()
    abortRef.current = controller
    let restarting = false
    let failure = null
    try {
      await api.installUpdate({
        version: info?.latest_version,
        signal: controller.signal,
        onEvent: (event) => {
          if (event.type === 'progress') {
            setProgress((prev) => ({
              percent:
                typeof event.percent === 'number' ? Math.max(0, Math.min(100, event.percent)) : prev.percent,
              completed: Number(event.completed ?? prev.completed) || 0,
              total: Number(event.total ?? prev.total) || prev.total,
              status: event.status || prev.status,
            }))
          } else if (event.type === 'restarting') {
            restarting = true
            setPhase('restarting')
            setProgress((prev) => ({
              ...prev,
              percent: 100,
              status: event.message || 'Update verified. Restarting Anime Tracker…',
            }))
          } else if (event.type === 'error') {
            failure = event.message || 'The update failed. Please try again.'
          }
        },
      })
    } catch (err) {
      if (err?.name !== 'AbortError') {
        failure = err?.message || 'The update failed. Check your internet connection and try again.'
      }
    } finally {
      abortRef.current = null
    }

    if (failure) {
      setError(failure)
      setPhase('error')
      return
    }
    if (!restarting) {
      setError('The update did not finish. Please try again.')
      setPhase('error')
    }
  }, [busy, info?.asset_size, info?.latest_version])

  if (!open || !info) return null

  const latest = info.latest_version || 'new version'
  const current = info.current_version || health?.version || ''
  const canSelfUpdate = Boolean(info.can_self_update)
  const percent = Math.max(0, Math.min(100, Number(progress.percent) || 0))
  const notes = String(info.release_notes || '').trim() || 'A new version of Anime Tracker is ready.'

  return (
    <div
      className="fixed inset-0 z-[86] flex items-end justify-center overflow-y-auto bg-black/75 p-0 backdrop-blur-sm sm:items-center sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose?.()
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="update-title"
        className="relative my-0 w-full max-w-xl animate-fade-up rounded-t-3xl border border-white/[0.1] bg-[#10131b] shadow-float outline-none sm:my-auto sm:rounded-3xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-white/[0.06] px-5 py-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-brand-400/30 bg-brand-500/15 text-brand-100">
              <ArrowUpCircle size={19} />
            </span>
            <div className="min-w-0">
              <h2 id="update-title" className="font-display text-[16px] font-semibold tracking-tight text-white">
                Update available · v{latest}
              </h2>
              <p className="mt-0.5 text-[11.5px] text-slate-500">
                You have v{current}. Your list, ranks, notes and settings are kept during updates.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            disabled={busy}
            className="icon-btn disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Close update dialog"
          >
            <X size={17} />
          </button>
        </div>

        <div className="max-h-[calc(100vh-190px)] space-y-4 overflow-y-auto p-5 sm:p-6">
          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <span className="text-[12px] font-medium text-slate-200">What&apos;s new</span>
              {info.published_at && (
                <span className="text-[10.5px] text-slate-500">
                  Released {new Date(info.published_at).toLocaleDateString()}
                </span>
              )}
            </div>
            <div className="max-h-56 overflow-y-auto rounded-2xl border border-white/[0.06] bg-black/20 px-4 py-3">
              <Markdown className="text-[12.5px] leading-relaxed text-slate-300">{notes}</Markdown>
            </div>
          </div>

          {phase === 'idle' && (
            <>
              {canSelfUpdate ? (
                <div className="flex items-start gap-2 rounded-xl border border-white/[0.055] bg-white/[0.02] px-3.5 py-2.5 text-[11px] leading-relaxed text-slate-400">
                  <ShieldCheck size={14} className="mt-0.5 shrink-0 text-emerald-400/80" />
                  <span>
                    Anime Tracker downloads the new installer
                    {info.asset_size ? ` (${formatMB(info.asset_size)})` : ''}, verifies its SHA-256 checksum, then
                    restarts and finishes installing by itself. Please keep the app open while it runs.
                  </span>
                </div>
              ) : (
                <div className="flex items-start gap-2 rounded-xl border border-amber-400/20 bg-amber-400/[0.05] px-3.5 py-2.5 text-[11.5px] leading-relaxed text-amber-100/90">
                  <AlertCircle size={14} className="mt-0.5 shrink-0 text-amber-300" />
                  <span>
                    One-click updates are available in the installed desktop app. You&apos;re currently running a
                    development copy — download the installer from the GitHub release page instead.
                  </span>
                </div>
              )}
              {error && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-xl border border-rose-400/20 bg-rose-500/[0.08] px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-100"
                >
                  <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-300" />
                  {error}
                </div>
              )}
            </>
          )}

          {phase === 'installing' && (
            <div className="rounded-2xl border border-brand-400/25 bg-brand-500/[0.07] p-4">
              <div className="flex items-center justify-between gap-3">
                <span className="flex min-w-0 items-center gap-2 text-[12.5px] font-medium text-brand-50">
                  <Download size={14} className="shrink-0 text-brand-200" />
                  <span className="truncate">{progress.status || 'Downloading update…'}</span>
                </span>
                <span className="shrink-0 font-mono text-[12.5px] font-semibold tabular-nums text-brand-100">
                  {percent.toFixed(0)}%
                </span>
              </div>
              <div className="mt-3 h-2.5 overflow-hidden rounded-full bg-white/[0.08]">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-brand-400 to-fuchsia-400 transition-[width] duration-300"
                  style={{ width: `${percent}%` }}
                />
              </div>
              <div className="mt-2 flex items-center justify-between gap-2 text-[10.5px] text-slate-500">
                <span className="tabular-nums">
                  {formatMB(progress.completed)}
                  {progress.total ? ` / ${formatMB(progress.total)}` : ''}
                </span>
                <span>Keep Anime Tracker open — it will restart by itself.</span>
              </div>
            </div>
          )}

          {phase === 'restarting' && (
            <div className="flex items-start gap-3 rounded-2xl border border-emerald-400/25 bg-emerald-400/[0.07] p-4">
              <Loader2 size={18} className="mt-0.5 shrink-0 animate-spin text-emerald-300" />
              <div>
                <div className="text-[13px] font-medium text-emerald-100">
                  Restarting to finish installing v{latest}…
                </div>
                <p className="mt-1 text-[11.5px] leading-relaxed text-emerald-100/70">
                  Anime Tracker will close, install the update silently, and reopen on its own. Don&apos;t close it
                  manually.
                </p>
              </div>
            </div>
          )}

          {phase === 'error' && error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-rose-400/20 bg-rose-500/[0.08] px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-100"
            >
              <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-300" />
              {error}
            </div>
          )}

          {phase === 'done' && (
            <div className="flex items-start gap-2 rounded-xl border border-emerald-400/20 bg-emerald-400/[0.07] px-3.5 py-2.5 text-[12px] leading-relaxed text-emerald-100">
              <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-emerald-300" />
              The update is ready. Anime Tracker will restart shortly.
            </div>
          )}
        </div>

        <div className="flex flex-col-reverse gap-2 border-t border-white/[0.06] bg-white/[0.018] px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <a
            href={info.html_url || 'https://github.com/Kerveros156/anime-tracker/releases/latest'}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center justify-center gap-1.5 text-[11.5px] text-slate-400 transition-colors hover:text-slate-200"
          >
            <ExternalLink size={12} />
            View release on GitHub
          </a>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center">
            {!busy && (
              <button type="button" onClick={handleClose} className="btn-ghost h-10 justify-center px-4 text-[12.5px]">
                {phase === 'error' ? 'Close' : 'Later'}
              </button>
            )}
            {canSelfUpdate && phase !== 'restarting' && phase !== 'done' && (
              <button
                type="button"
                onClick={handleInstall}
                disabled={phase === 'installing'}
                className="btn-primary h-10 justify-center px-4 text-[12.5px]"
              >
                {phase === 'installing' ? (
                  <>
                    <Loader2 size={14} className="animate-spin" />
                    Downloading…
                  </>
                ) : phase === 'error' ? (
                  <>
                    <RefreshCw size={14} />
                    Try again
                  </>
                ) : (
                  <>
                    <Sparkles size={14} />
                    Update &amp; restart
                  </>
                )}
              </button>
            )}
            {!canSelfUpdate && (
              <a
                href={info.html_url || 'https://github.com/Kerveros156/anime-tracker/releases/latest'}
                target="_blank"
                rel="noreferrer"
                className="btn-primary h-10 justify-center px-4 text-[12.5px]"
              >
                <ExternalLink size={14} />
                Open release page
              </a>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
