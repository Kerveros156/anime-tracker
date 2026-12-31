import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  AlertCircle,
  BookOpen,
  CalendarClock,
  Check,
  ChevronRight,
  Clock3,
  Eye,
  Loader2,
  Minus,
  Play,
  Plus,
} from 'lucide-react'
import { api } from '../api'
import { countListCategories, matchesListFilter, MEDIA_FILTERS, ROMANCE_FILTERS } from '../lib/listCategories'
import {
  categoryLabel,
  clampInt,
  cn,
  computeBehind,
  mediaClass,
  mediaLabel,
  nextReleaseInfo,
  progressLabel,
  statusClass,
  statusLabel,
  UNIT_LABELS,
  unitsSummary,
} from '../lib/format'
import Cover from './Cover'
import EntryDetailModal from './EntryDetailModal'

function StatusSkeleton() {
  return (
    <div className="space-y-2.5">
      {[0, 1, 2, 3].map((index) => (
        <div
          key={index}
          className="flex items-center gap-4 rounded-xl border-[1.5px] border-ink/15 bg-paper-50 p-3.5"
        >
          <div className="shimmer h-[96px] w-[68px] rounded-lg" />
          <div className="flex-1 space-y-2.5">
            <div className="shimmer h-4 w-2/5 rounded-md" />
            <div className="shimmer h-3 w-1/3 rounded-md" />
            <div className="shimmer h-8 w-56 rounded-lg" />
          </div>
        </div>
      ))}
    </div>
  )
}

function ProgressControl({ entry, disabled, onCommit }) {
  const [draft, setDraft] = useState(String(entry.progress ?? 0))
  const [focused, setFocused] = useState(false)
  const inputRef = useRef(null)
  const max = entry.total_units ?? null

  useEffect(() => {
    if (!focused) setDraft(String(entry.progress ?? 0))
  }, [entry.progress, focused])

  const current = clampInt(draft, 0, max)
  const minReached = current <= 0
  const maxReached = max != null && current >= max

  const commitDraft = () => {
    setFocused(false)
    const next = clampInt(draft, 0, max)
    setDraft(String(next))
    if (next !== entry.progress) onCommit(next)
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex items-center overflow-hidden rounded-xl border-[1.5px] border-ink bg-paper-50 shadow-tiny">
        <button
          type="button"
          onClick={() => onCommit(Math.max(0, Number(entry.progress || 0) - 1))}
          disabled={disabled || Number(entry.progress || 0) <= 0}
          aria-label={`Remove one ${UNIT_LABELS[entry.media_type]?.shortLower || 'unit'} from ${entry.title}`}
          title="-1"
          className="flex h-9 w-9 items-center justify-center text-ink-700 transition-colors hover:bg-paper-200 hover:text-ink disabled:cursor-not-allowed disabled:opacity-35"
        >
          <Minus size={15} />
        </button>
        <div className="flex h-9 items-center border-x-[1.5px] border-ink/15 px-1">
          <input
            ref={inputRef}
            type="number"
            inputMode="numeric"
            min={0}
            max={max ?? undefined}
            value={draft}
            disabled={disabled}
            onFocus={(event) => {
              setFocused(true)
              event.target.select()
            }}
            onChange={(event) => setDraft(event.target.value.replace(/[^\d]/g, '').slice(0, 6))}
            onBlur={commitDraft}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                inputRef.current?.blur()
              } else if (event.key === 'Escape') {
                event.preventDefault()
                setDraft(String(entry.progress ?? 0))
                setFocused(false)
                inputRef.current?.blur()
              }
            }}
            aria-label={`Current ${UNIT_LABELS[entry.media_type]?.long || 'progress'} for ${entry.title}`}
            title="Type a number and press Enter"
            className="h-full w-12 bg-transparent text-center text-[13.5px] font-bold tabular-nums text-ink disabled:opacity-50"
          />
          <span className="pl-0.5 pr-1.5 font-mono text-[11px] tabular-nums text-ink-500">
            {max != null ? `/ ${max}` : ''}
          </span>
        </div>
        <button
          type="button"
          onClick={() => onCommit(Math.min(max ?? Number.MAX_SAFE_INTEGER, Number(entry.progress || 0) + 1))}
          disabled={disabled || maxReached}
          aria-label={`Add one ${UNIT_LABELS[entry.media_type]?.shortLower || 'unit'} to ${entry.title}`}
          title="+1"
          className="flex h-9 w-9 items-center justify-center text-ink-700 transition-colors hover:bg-paper-200 hover:text-ink disabled:cursor-not-allowed disabled:opacity-35"
        >
          <Plus size={15} />
        </button>
      </div>
      {minReached && Number(entry.progress || 0) === 0 && (
        <span className="hidden font-mono text-[10px] uppercase tracking-wider text-ink-500 sm:inline">
          Not started yet
        </span>
      )}
    </div>
  )
}

function StatusCard({
  entry,
  nowMs,
  onCommit,
  onComplete,
  onOpenDetail,
  busy,
  tracking,
  trackingBusy,
  onTrack,
  onOpenTrackingSettings,
}) {
  const units = UNIT_LABELS[entry.media_type] || UNIT_LABELS.ANIME
  const behind = computeBehind(entry)
  const nextRelease = nextReleaseInfo(entry, nowMs)
  const completed = Boolean(entry.user_completed)
  const progressNow = Number(entry.progress || 0)
  const cap = entry.total_units ?? entry.latest_aired_unit ?? null
  const nextUnit = cap != null && cap > 0 && progressNow >= cap ? Math.max(1, progressNow) : progressNow + 1
  const trackOpen = trackingBusy === `open:${entry.id}`
  const totalForBar = entry.total_units ?? entry.latest_aired_unit ?? null
  const barPercent =
    totalForBar && Number(totalForBar) > 0
      ? Math.min(100, Math.max(0, Math.round((Number(entry.progress || 0) / Number(totalForBar)) * 100)))
      : 0

  return (
    <article
      className={cn(
        'group relative overflow-hidden rounded-xl border-[1.5px] border-ink/20 bg-paper-50 shadow-card transition-all duration-200 hover:border-ink hover:shadow-ink',
        busy && 'opacity-75',
      )}
    >
      <div
        className={cn(
          'absolute inset-y-0 left-0 w-[4px]',
          behind > 0
            ? 'bg-amber-500'
            : nextRelease
              ? 'bg-indigo-600'
              : 'bg-brand-500',
        )}
      />
      <div className="flex flex-col gap-3.5 p-3.5 pl-4 sm:flex-row sm:items-center sm:gap-4 sm:p-4 sm:pl-5">
        <button
          type="button"
          onClick={() => onOpenDetail(entry)}
          className="relative mx-auto w-[76px] shrink-0 sm:mx-0"
          aria-label={`Open details for ${entry.title}`}
        >
          <Cover
            src={entry.cover_image}
            alt={entry.title}
            mediaType={entry.media_type}
            size="thumb"
            className="aspect-[2/3] w-full rounded-lg border-[1.5px] border-ink/70 shadow-frame transition-transform duration-200 group-hover:-translate-y-0.5 group-hover:-rotate-1"
            iconSize={22}
          />
        </button>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
            <button
              type="button"
              onClick={() => onOpenDetail(entry)}
              className="min-w-0 text-left"
            >
              <h3 className="line-clamp-1 font-display text-[16px] font-bold tracking-tight text-ink transition-colors group-hover:text-brand-700">
                {entry.title}
              </h3>
            </button>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className={cn('chip px-2 py-0.5 text-[9.5px]', mediaClass(entry.media_type))}>
                {mediaLabel(entry.media_type)}
              </span>
              <span className={cn('chip px-2 py-0.5 text-[9.5px]', statusClass(entry.status))}>
                {entry.status === 'RELEASING' && (
                  <span className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-sky-600" />
                )}
                {statusLabel(entry.status)}
              </span>
              {completed && (
                <span className="chip border border-emerald-700/25 bg-emerald-600/10 px-2 py-0.5 text-[9.5px] text-emerald-800">
                  <Check size={10} /> You completed it
                </span>
              )}
            </div>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[11.5px]">
            <span className="font-semibold tabular-nums text-ink-800">{progressLabel(entry)}</span>
            {entry.total_units != null && (
              <span className="text-ink-500">· {unitsSummary(entry.media_type, entry.total_units)} total</span>
            )}
            {behind > 0 && (
              <span className="inline-flex items-center gap-1 rounded-md border border-amber-700/30 bg-amber-100/70 px-2 py-0.5 font-mono text-[9.5px] font-medium uppercase tracking-wide text-amber-900">
                <Clock3 size={10} />
                Behind by {behind} {behind === 1 ? units.shortLower : units.plural}
              </span>
            )}
            {nextRelease && (
              <span
                title={nextRelease.detail}
                className={cn(
                  'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[9.5px] font-medium uppercase tracking-wide',
                  nextRelease.tone === 'now'
                    ? 'border-emerald-700/30 bg-emerald-600/10 text-emerald-800'
                    : nextRelease.tone === 'soon'
                      ? 'border-sky-700/30 bg-sky-500/10 text-sky-800'
                      : nextRelease.tone === 'tba'
                        ? 'border-amber-700/30 bg-amber-500/15 text-amber-900'
                        : 'border-ink/20 bg-paper-100 text-ink-700',
                )}
              >
                {nextRelease.tone === 'now' ? <Activity size={10} /> : <CalendarClock size={10} />}
                {nextRelease.chipLabel}
              </span>
            )}
          </div>

          {barPercent > 0 && (
            <div className="mt-2.5 h-1.5 max-w-md overflow-hidden rounded-full border border-ink/15 bg-paper-200">
              <div
                className={cn(
                  'h-full rounded-full transition-[width] duration-300',
                  behind > 0 ? 'bg-amber-500' : 'bg-brand-500',
                )}
                style={{ width: `${barPercent}%` }}
              />
            </div>
          )}

          {nextRelease && (
            <div
              className="mt-1.5 flex items-start gap-1.5 text-[11px] text-ink-600"
              title={nextRelease.detail}
            >
              <CalendarClock size={12} className="mt-0.5 shrink-0 text-ink-400" />
              <span className="min-w-0">
                <span className="font-mono text-[9.5px] uppercase tracking-wider text-ink-500">
                  Next release:
                </span>{' '}
                <span className="font-semibold text-ink-800">{nextRelease.summary}</span>
              </span>
            </div>
          )}

          <div className="mt-3.5 flex flex-wrap items-center gap-2">
            {tracking?.state === 'enabled' ? (
              <button
                type="button"
                onClick={() => onTrack?.(entry)}
                disabled={busy || Boolean(trackingBusy)}
                title={`Open “${entry.title}” in the managed browser at ${units.short} ${nextUnit}`}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border-[1.5px] border-brand-700/45 bg-brand-500 px-3 text-[12px] font-semibold text-brand-fg shadow-xs transition-all hover:bg-brand-600 active:translate-x-px active:translate-y-px disabled:cursor-not-allowed disabled:opacity-55"
              >
                {trackOpen ? (
                  <Loader2 size={13} className="animate-spin" />
                ) : entry.media_type === 'ANIME' ? (
                  <Play size={13} />
                ) : (
                  <BookOpen size={13} />
                )}
                {entry.media_type === 'ANIME' ? 'Watch' : 'Read'} {units.short} {nextUnit}
              </button>
            ) : tracking ? (
              <button
                type="button"
                onClick={onOpenTrackingSettings}
                title="Watch/Read tracking is optional and off. Turn it on in Settings."
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border-[1.5px] border-dashed border-ink/35 bg-paper-50 px-3 text-[12px] font-semibold text-ink-700 transition-colors hover:border-brand-600 hover:text-brand-700"
              >
                <Eye size={13} />
                {entry.media_type === 'ANIME' ? 'Watch' : 'Read'} in browser
              </button>
            ) : null}
            <ProgressControl entry={entry} disabled={busy} onCommit={(value) => onCommit(entry, value)} />
            <button
              type="button"
              onClick={() => onComplete(entry)}
              disabled={busy}
              title={
                completed
                  ? 'Click to mark as not completed'
                  : entry.status === 'FINISHED'
                    ? 'Mark finished and hide from Status'
                    : 'Mark caught up as completed'
              }
              className={cn(
                'inline-flex h-9 items-center gap-1.5 rounded-xl border-[1.5px] px-3 text-[12px] font-semibold transition-all active:translate-x-px active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50',
                completed
                  ? 'border-emerald-700/40 bg-emerald-600/10 text-emerald-800 hover:bg-emerald-600/15'
                  : 'border-ink/30 bg-paper-50 text-ink-800 shadow-xs hover:border-emerald-700/50 hover:bg-emerald-100/60 hover:text-emerald-900 hover:shadow-none',
              )}
            >
              <Check size={13} />
              {completed ? 'Completed' : 'Mark Completed'}
            </button>
            <button
              type="button"
              onClick={() => onOpenDetail(entry)}
              className="ml-auto inline-flex h-9 items-center gap-1 rounded-lg px-2.5 text-[12px] font-semibold text-ink-600 transition-colors hover:bg-paper-200 hover:text-ink"
            >
              Details
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>
    </article>
  )
}

export default function StatusView({
  refreshKey,
  onDataChanged,
  onNavigate,
  notify,
  totalEntries,
  romanceMode = false,
  categoryCounts,
  tracking = null,
  trackingBusy = null,
  onTrack,
  onOpenTrackingSettings,
}) {
  const [entries, setEntries] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [filter, setFilter] = useState('ALL')
  const tabs = romanceMode ? ROMANCE_FILTERS : MEDIA_FILTERS
  const activeFilter = tabs.some(([value]) => value === filter) ? filter : tabs[0][0]
  const [busyIds, setBusyIds] = useState(() => new Set())
  const [errorBanner, setErrorBanner] = useState(null)
  const [detailEntry, setDetailEntry] = useState(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [reloadToken, setReloadToken] = useState(0)
  const loadedOnceRef = useRef(false)

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 30000)
    return () => window.clearInterval(timer)
  }, [])

  const loadStatus = useCallback(async (signal) => {
    try {
      const data = await api.listStatus(signal)
      setEntries(Array.isArray(data) ? data : [])
      setLoadError(null)
    } catch (err) {
      if (err?.name === 'AbortError') return
      setLoadError(err?.message || 'Could not load your active list.')
    } finally {
      if (!signal?.aborted) {
        loadedOnceRef.current = true
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    if (!loadedOnceRef.current) setLoading(true)
    loadStatus(controller.signal)
    return () => controller.abort()
  }, [refreshKey, reloadToken, loadStatus])

  // Close a stale detail modal if the entry is no longer active after an update.
  useEffect(() => {
    if (detailEntry && !entries.some((entry) => entry.id === detailEntry.id)) {
      setDetailEntry(null)
    }
  }, [entries, detailEntry])

  const setBusy = (id, busy) => {
    setBusyIds((prev) => {
      const next = new Set(prev)
      if (busy) next.add(id)
      else next.delete(id)
      return next
    })
  }

  const handleCommit = async (entry, progress) => {
    if (busyIds.has(entry.id)) return
    const clamped = clampInt(progress, 0, entry.total_units ?? null)
    if (clamped === Number(entry.progress || 0)) return
    setErrorBanner(null)
    setBusy(entry.id, true)
    try {
      const updated = await api.updateEntry(entry.id, { progress: clamped })
      if (updated.status === 'FINISHED' && updated.user_completed) {
        setEntries((prev) => prev.filter((item) => item.id !== entry.id))
      } else {
        setEntries((prev) => prev.map((item) => (item.id === updated.id ? updated : item)))
      }
      onDataChanged?.()
    } catch (err) {
      setErrorBanner(err?.message || `Could not update progress for “${entry.title}”.`)
    } finally {
      setBusy(entry.id, false)
    }
  }

  const handleComplete = async (entry) => {
    if (busyIds.has(entry.id)) return
    const wasCompleted = Boolean(entry.user_completed)
    setErrorBanner(null)
    setBusy(entry.id, true)
    try {
      if (wasCompleted) {
        const updated = await api.updateEntry(entry.id, { user_completed: false })
        setEntries((prev) => prev.map((item) => (item.id === updated.id ? updated : item)))
        notify?.(`“${entry.title}” is marked as not completed.`, 'info')
      } else {
        const ceiling = entry.total_units ?? entry.latest_aired_unit ?? null
        const target = Math.max(Number(entry.progress || 0), ceiling ?? 0)
        const updated = await api.updateEntry(entry.id, { user_completed: true, progress: target })
        const hidden = updated.status === 'FINISHED' && updated.user_completed
        if (hidden) {
          setEntries((prev) => prev.filter((item) => item.id !== updated.id))
          notify?.(`Completed “${entry.title}” — removed from Status.`, 'success')
        } else {
          setEntries((prev) => prev.map((item) => (item.id === updated.id ? updated : item)))
          notify?.(`Marked “${updated.title}” as completed. It stays in Status while it's still releasing.`, 'success')
        }
      }
      onDataChanged?.()
    } catch (err) {
      setErrorBanner(err?.message || `Could not update “${entry.title}”.`)
    } finally {
      setBusy(entry.id, false)
    }
  }

  useEffect(() => {
    if (filter !== activeFilter) setFilter(activeFilter)
  }, [filter, activeFilter])

  const counts = useMemo(() => countListCategories(entries, romanceMode), [entries, romanceMode])
  const filtered = useMemo(
    () => entries.filter((entry) => matchesListFilter(entry, activeFilter, romanceMode)),
    [entries, activeFilter, romanceMode],
  )

  const behindCount = useMemo(
    () => entries.filter((entry) => computeBehind(entry) > 0).length,
    [entries],
  )
  const airingSoonCount = useMemo(
    () => entries.filter((entry) => nextReleaseInfo(entry, nowMs) != null).length,
    [entries, nowMs],
  )

  const handleModalSaved = (updated) => {
    if (updated) {
      setEntries((prev) => {
        const progress = Number(updated.progress || 0)
        const stillActive =
          !(updated.status === 'FINISHED' && updated.user_completed) &&
          ((updated.total_units != null && progress < updated.total_units) ||
            (updated.latest_aired_unit != null && progress < updated.latest_aired_unit) ||
            updated.status !== 'FINISHED')
        return stillActive
          ? prev.map((item) => (item.id === updated.id ? updated : item))
          : prev.filter((item) => item.id !== updated.id)
      })
    }
    onDataChanged?.()
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-4 pb-28 pt-6 sm:px-6 lg:px-8 lg:pb-12 lg:pt-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="eyebrow flex items-center gap-2">
              <span className="h-px w-5 bg-brand-600" />
              Now showing
            </div>
            <h1 className="mt-2 font-display text-[32px] font-extrabold leading-none tracking-tight text-ink sm:text-[38px]">
              Status
            </h1>
            <p className="mt-2.5 text-[13px] text-ink-600">
              Only your <span className="font-semibold text-ink">active, unfinished</span> titles — everything
              you&apos;re still watching or reading.
            </p>
          </div>
          {entries.length > 0 && (
            <div className="hidden flex-wrap items-center gap-2 sm:flex">
              {behindCount > 0 && (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-700/30 bg-amber-100/70 px-3 py-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-amber-900">
                  <Clock3 size={13} />
                  {behindCount} behind
                </span>
              )}
              {airingSoonCount > 0 && (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-sky-700/30 bg-sky-500/10 px-3 py-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-sky-800">
                  <CalendarClock size={13} />
                  {airingSoonCount} with next release
                </span>
              )}
            </div>
          )}
        </div>

        {errorBanner && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-4 py-3 text-[12.5px] leading-relaxed text-rose-950"
          >
            <AlertCircle size={16} className="mt-0.5 shrink-0 text-rose-700" />
            <span className="min-w-0 flex-1">{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="shrink-0 rounded-lg px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-rose-800 hover:bg-rose-200/60"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="mb-4 mt-7 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-[20px] font-extrabold tracking-tight text-ink">In progress</h2>
            <p className="mt-0.5 text-[11.5px] text-ink-500">
              Use − / +, type a number, or mark a title completed to clear it from Status.
            </p>
          </div>
          <div
            className="segmented"
            role="tablist"
            aria-label="Filter active titles"
          >
            {tabs.map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={activeFilter === value}
                onClick={() => setFilter(value)}
                className={cn('segmented-btn', activeFilter === value && 'segmented-btn-active')}
              >
                {label}
                <span
                  className={cn(
                    'ml-1 tabular-nums',
                    activeFilter === value ? 'text-brand-300' : 'text-ink-400',
                  )}
                >
                  {counts[value]}
                </span>
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <StatusSkeleton />
        ) : loadError ? (
          <div role="alert" className="panel flex flex-col items-center px-6 py-12 text-center">
            <AlertCircle size={24} className="text-brand-600" />
            <h3 className="mt-3 font-display text-[17px] font-bold text-ink">Couldn&apos;t load your status</h3>
            <p className="mt-1.5 max-w-md text-[12.5px] text-ink-600">{loadError}</p>
            <button
              type="button"
              onClick={() => {
                setLoading(true)
                setReloadToken((token) => token + 1)
              }}
              className="btn-ghost mt-4 h-9 px-4 text-[12.5px]"
            >
              Try again
            </button>
          </div>
        ) : entries.length === 0 ? (
          <div className="panel flex flex-col items-center px-6 py-14 text-center">
            <div className="flex h-14 w-14 -rotate-3 items-center justify-center rounded-[10px] border-2 border-emerald-800 bg-emerald-600 text-emerald-fg shadow-seal">
              <Check size={24} strokeWidth={2.4} />
            </div>
            <h3 className="mt-4 font-display text-[22px] font-extrabold tracking-tight text-ink">
              You&apos;re all caught up
            </h3>
            <p className="mt-2 max-w-md text-[13px] leading-relaxed text-ink-600">
              Nothing unfinished right now. Titles you add or leave in progress will show up here automatically;
              finished ones stay in My List.
            </p>
            <button type="button" onClick={() => onNavigate?.('list')} className="btn-primary mt-5 h-10 px-4 text-[13px]">
              Go to My List
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="rounded-2xl border-[1.5px] border-dashed border-ink/25 bg-paper-50 px-5 py-10 text-center">
            <p className="text-[13px] text-ink-700">
              No active {activeFilter.toLowerCase()} titles right now.
            </p>
            <button
              type="button"
              onClick={() => setFilter('ALL')}
              className="btn-ghost mt-3 h-8 px-3 text-[12px]"
            >
              Show all {counts.ALL} active titles
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            {filtered.map((entry) => (
              <StatusCard
                key={entry.id}
                entry={entry}
                nowMs={nowMs}
                busy={busyIds.has(entry.id)}
                onCommit={handleCommit}
                onComplete={handleComplete}
                onOpenDetail={setDetailEntry}
                tracking={tracking}
                trackingBusy={trackingBusy}
                onTrack={onTrack}
                onOpenTrackingSettings={onOpenTrackingSettings}
              />
            ))}
          </div>
        )}
      </div>

      {detailEntry && (
        <EntryDetailModal
          entry={entries.find((item) => item.id === detailEntry.id) || detailEntry}
          totalRanked={
            romanceMode
              ? Math.max(
                  Number(categoryCounts?.[detailEntry.ranking_category] || 0),
                  detailEntry.rank_position || 1,
                )
              : Math.max(totalEntries || 0, detailEntry.rank_position || 1)
          }
          rankScope={categoryLabel(detailEntry.ranking_category)}
          onClose={() => setDetailEntry(null)}
          onSaved={handleModalSaved}
          onDeleted={(deleted) => {
            setEntries((prev) => prev.filter((item) => item.id !== deleted.id))
            onDataChanged?.()
          }}
          notify={notify}
        />
      )}
    </div>
  )
}
