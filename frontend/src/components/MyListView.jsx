import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  Check,
  ChevronRight,
  GripVertical,
  ListOrdered,
  Loader2,
  Plus,
  Search,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react'
import { api } from '../api'
import {
  clampInt,
  cn,
  formatLabel,
  mediaClass,
  mediaLabel,
  progressLabel,
  statusClass,
  statusLabel,
  unitsSummary,
} from '../lib/format'
import Cover from './Cover'
import EntryDetailModal from './EntryDetailModal'

const EMPTY_MANUAL = {
  title: '',
  media_type: 'ANIME',
  status: 'FINISHED',
  total_units: '',
  latest_aired_unit: '',
  progress: '',
}

function RankControl({ entry, maxRank, disabled, onSave }) {
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(String(entry.rank_position ?? ''))
  const inputRef = useRef(null)
  const cancelledRef = useRef(false)

  useEffect(() => {
    if (!editing) setValue(String(entry.rank_position ?? ''))
  }, [entry.rank_position, editing])

  useEffect(() => {
    if (editing) {
      inputRef.current?.focus()
      inputRef.current?.select()
    }
  }, [editing])

  const cancel = () => {
    cancelledRef.current = true
    inputRef.current?.blur()
  }

  const commit = () => {
    if (cancelledRef.current) {
      cancelledRef.current = false
      setEditing(false)
      setValue(String(entry.rank_position ?? ''))
      return
    }
    const next = clampInt(value, 1, maxRank)
    setEditing(false)
    setValue(String(next))
    if (next !== entry.rank_position) onSave(next)
  }

  if (editing) {
    return (
      <input
        ref={inputRef}
        type="number"
        min={1}
        max={maxRank}
        value={value}
        onChange={(event) => setValue(event.target.value.replace(/[^\d]/g, '').slice(0, 5))}
        onBlur={commit}
        onClick={(event) => event.stopPropagation()}
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault()
            event.currentTarget.blur()
          } else if (event.key === 'Escape') {
            event.preventDefault()
            cancel()
          }
        }}
        aria-label={`New rank for ${entry.title}`}
        className="h-8 w-12 shrink-0 rounded-lg border border-brand-400/60 bg-ink-900 text-center font-display text-[15px] font-semibold tabular-nums text-white shadow-[0_0_0_3px_rgba(139,124,246,0.12)]"
      />
    )
  }

  return (
    <button
      type="button"
      disabled={disabled}
      onClick={(event) => {
        event.stopPropagation()
        cancelledRef.current = false
        setValue(String(entry.rank_position ?? ''))
        setEditing(true)
      }}
      onMouseDown={(event) => event.stopPropagation()}
      title="Click to type a new rank"
      aria-label={`Rank ${entry.rank_position}. Click to edit.`}
      className="flex h-8 w-11 shrink-0 items-center justify-center rounded-lg font-display text-[17px] font-semibold tabular-nums text-slate-300 transition-colors hover:bg-white/[0.06] hover:text-white disabled:opacity-50"
    >
      {entry.rank_position}.
    </button>
  )
}

function ListSkeleton() {
  return (
    <div className="space-y-2.5">
      {[0, 1, 2, 3, 4].map((index) => (
        <div
          key={index}
          className="flex items-center gap-3 rounded-2xl border border-white/[0.05] bg-ink-850 px-4 py-3"
        >
          <div className="shimmer h-8 w-5 rounded-lg" />
          <div className="shimmer h-6 w-8 rounded-lg" />
          <div className="shimmer h-[64px] w-11 rounded-lg" />
          <div className="flex-1 space-y-2">
            <div className="shimmer h-3.5 w-1/2 rounded-full" />
            <div className="shimmer h-3 w-2/3 rounded-full" />
          </div>
        </div>
      ))}
    </div>
  )
}

function SearchResultRow({ result, inList, adding, onAdd }) {
  const unitText =
    result.media_type === 'MANGA'
      ? unitsSummary('MANGA', result.total_units) || (result.status === 'RELEASING' ? 'Publishing' : '')
      : unitsSummary('ANIME', result.total_units) ||
        (result.latest_aired_unit != null ? `${result.latest_aired_unit} aired` : '')
  const meta = [formatLabel(result.format), statusLabel(result.status), unitText].filter(Boolean)
  return (
    <div className="flex items-center gap-3 rounded-xl px-2 py-2 transition-colors hover:bg-white/[0.035]">
      <Cover
        src={result.cover_image}
        alt={result.title}
        mediaType={result.media_type}
        className="h-[62px] w-[44px] rounded-lg border border-white/[0.07]"
        iconSize={16}
      />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13.5px] font-medium text-slate-100">{result.title}</span>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] text-slate-500">
          <span className={cn('chip px-1.5 py-0.5 text-[10px]', mediaClass(result.media_type))}>
            {mediaLabel(result.media_type)}
          </span>
          <span>{meta.join(' · ')}</span>
          {result.season_year && <span>· {result.season_year}</span>}
        </div>
        {result.genres?.length > 0 && (
          <div className="mt-1 truncate text-[11px] text-slate-600">{result.genres.slice(0, 4).join(', ')}</div>
        )}
      </div>
      <button
        type="button"
        onClick={() => onAdd(result)}
        disabled={inList || adding}
        className={cn(
          'h-9 shrink-0 px-3 text-[12px]',
          inList
            ? 'btn cursor-default border border-emerald-400/15 bg-emerald-400/[0.07] text-emerald-300 opacity-100'
            : 'btn-soft',
        )}
      >
        {inList ? (
          <>
            <Check size={13} /> In list
          </>
        ) : adding ? (
          <>
            <Loader2 size={13} className="animate-spin" /> Adding
          </>
        ) : (
          <>
            <Plus size={14} /> Add
          </>
        )}
      </button>
    </div>
  )
}

export default function MyListView({ refreshKey, onDataChanged, notify }) {
  const [entries, setEntries] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [filter, setFilter] = useState('ALL')

  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [searchedQuery, setSearchedQuery] = useState('')
  const [results, setResults] = useState([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState(null)
  const [searchRetryKey, setSearchRetryKey] = useState(0)
  const [addingId, setAddingId] = useState(null)

  const [manualOpen, setManualOpen] = useState(false)
  const [manual, setManual] = useState(EMPTY_MANUAL)
  const [manualSaving, setManualSaving] = useState(false)
  const [manualError, setManualError] = useState(null)

  const [detailEntry, setDetailEntry] = useState(null)
  const [draggingId, setDraggingId] = useState(null)
  const [dragOverId, setDragOverId] = useState(null)
  const [savingRankId, setSavingRankId] = useState(null)

  const searchInputRef = useRef(null)
  const loadedOnceRef = useRef(false)
  const dragIdRef = useRef(null)
  const justDraggedRef = useRef(false)

  const fetchEntries = useCallback(async (signal) => {
    try {
      const data = await api.listEntries(signal)
      setEntries(Array.isArray(data) ? data : [])
      setLoadError(null)
    } catch (err) {
      if (err?.name === 'AbortError') return
      setLoadError(err?.message || 'Could not load your list.')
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
    fetchEntries(controller.signal)
    return () => controller.abort()
  }, [refreshKey, fetchEntries])

  // Debounce typing before hitting the cached AniList search endpoint.
  useEffect(() => {
    const trimmed = query.trim()
    if (trimmed.length < 2) {
      setDebouncedQuery('')
      return undefined
    }
    const timer = window.setTimeout(() => setDebouncedQuery(trimmed), 450)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    if (debouncedQuery.length < 2) {
      setResults([])
      setSearchError(null)
      setSearchLoading(false)
      setSearchedQuery('')
      return undefined
    }
    const controller = new AbortController()
    setSearchLoading(true)
    setSearchError(null)
    api
      .searchAniList({ query: debouncedQuery, perPage: 8, signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return
        setResults(Array.isArray(data.results) ? data.results : [])
        setSearchedQuery(debouncedQuery)
        setSearchLoading(false)
      })
      .catch((err) => {
        if (err?.name === 'AbortError') return
        setSearchError(err?.message || 'AniList search failed. Check your connection and try again.')
        setResults([])
        setSearchLoading(false)
      })
    return () => controller.abort()
  }, [debouncedQuery, searchRetryKey])

  const trimmedQuery = query.trim()
  const searchActive = trimmedQuery.length >= 2
  const searchPending = searchActive && (searchLoading || debouncedQuery !== trimmedQuery || searchedQuery !== trimmedQuery)

  const existingByAnilist = useMemo(() => {
    const map = new Map()
    for (const entry of entries) {
      if (entry.anilist_id != null) map.set(Number(entry.anilist_id), entry)
    }
    return map
  }, [entries])

  const existingTitles = useMemo(() => {
    return new Set(entries.filter((entry) => entry.anilist_id == null).map((entry) => entry.title.trim().toLowerCase()))
  }, [entries])

  const counts = useMemo(
    () => ({
      ALL: entries.length,
      ANIME: entries.filter((entry) => entry.media_type === 'ANIME').length,
      MANGA: entries.filter((entry) => entry.media_type === 'MANGA').length,
    }),
    [entries],
  )

  const filtered = useMemo(
    () => entries.filter((entry) => filter === 'ALL' || entry.media_type === filter),
    [entries, filter],
  )

  const refreshAll = () => onDataChanged?.()

  const focusSearch = () => {
    searchInputRef.current?.focus()
    searchInputRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  const handleClearSearch = () => {
    setQuery('')
    setDebouncedQuery('')
    setResults([])
    setSearchError(null)
    setSearchLoading(false)
    searchInputRef.current?.focus()
  }

  const handleAddResult = async (result) => {
    if (addingId != null) return
    setAddingId(result.anilist_id)
    try {
      const created = await api.addEntry({ anilist_id: result.anilist_id })
      notify?.(`Added “${created.title}” at rank #${created.rank_position}.`, 'success')
    } catch (err) {
      if (err?.code === 'duplicate_entry') {
        notify?.(err.message || 'That title is already in your list.', 'info')
      } else {
        notify?.(err?.message || 'Could not add that title.', 'error')
      }
    } finally {
      setAddingId(null)
      refreshAll()
    }
  }

  const handleManualChange = (field) => (event) => {
    setManual((prev) => ({ ...prev, [field]: event.target.value }))
  }

  const handleManualSubmit = async (event) => {
    event.preventDefault()
    if (manualSaving) return
    const title = manual.title.trim()
    if (!title) {
      setManualError('Give the title a name first.')
      return
    }
    setManualSaving(true)
    setManualError(null)
    const toNumberOrNull = (value) => {
      const text = String(value).trim()
      if (!text) return null
      const parsed = Number.parseInt(text, 10)
      return Number.isFinite(parsed) ? parsed : null
    }
    try {
      const created = await api.addEntry({
        title,
        media_type: manual.media_type,
        status: manual.status,
        total_units: toNumberOrNull(manual.total_units),
        latest_aired_unit: toNumberOrNull(manual.latest_aired_unit),
        progress: toNumberOrNull(manual.progress) ?? 0,
      })
      notify?.(`Added “${created.title}” manually at rank #${created.rank_position}.`, 'success')
      setManual(EMPTY_MANUAL)
      setManualOpen(false)
      refreshAll()
    } catch (err) {
      setManualError(err?.message || 'Could not add this entry.')
    } finally {
      setManualSaving(false)
    }
  }

  const handleRankSave = async (entryId, requestedRank) => {
    const ordered = [...entries].sort((a, b) => (a.rank_position ?? 9999) - (b.rank_position ?? 9999))
    const moving = ordered.find((entry) => entry.id === entryId)
    if (!moving || ordered.length === 0) return
    const targetRank = clampInt(requestedRank, 1, ordered.length)
    if (targetRank === moving.rank_position) return

    const rest = ordered.filter((entry) => entry.id !== entryId)
    rest.splice(targetRank - 1, 0, moving)
    setEntries(rest.map((entry, index) => ({ ...entry, rank_position: index + 1 })))
    setSavingRankId(entryId)
    try {
      await api.updateEntry(entryId, { rank_position: targetRank })
      notify?.(`Moved “${moving.title}” to #${targetRank}.`, 'success')
      refreshAll()
    } catch (err) {
      notify?.(err?.message || 'Could not update the rank.', 'error')
      // Reload from SQLite even on failure to restore the true order.
      await fetchEntries()
    } finally {
      setSavingRankId(null)
    }
  }

  const handleDragStart = (event, entry) => {
    if (savingRankId != null) {
      event.preventDefault()
      return
    }
    dragIdRef.current = entry.id
    justDraggedRef.current = true
    setDraggingId(entry.id)
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', String(entry.id))
  }

  const handleDragOver = (event, entry) => {
    if (dragIdRef.current == null) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
    if (dragOverId !== entry.id) setDragOverId(entry.id)
  }

  const handleDragLeave = (event, entry) => {
    if (event.currentTarget.contains(event.relatedTarget)) return
    if (dragOverId === entry.id) setDragOverId(null)
  }

  const handleDrop = (event, targetEntry) => {
    event.preventDefault()
    const sourceId = dragIdRef.current ?? Number.parseInt(event.dataTransfer.getData('text/plain'), 10)
    dragIdRef.current = null
    setDraggingId(null)
    setDragOverId(null)
    window.setTimeout(() => {
      justDraggedRef.current = false
    }, 120)
    if (!sourceId || sourceId === targetEntry.id) return
    handleRankSave(sourceId, targetEntry.rank_position)
  }

  const handleDragEnd = () => {
    dragIdRef.current = null
    setDraggingId(null)
    setDragOverId(null)
    window.setTimeout(() => {
      justDraggedRef.current = false
    }, 120)
  }

  const handleRowClick = (entry) => {
    if (justDraggedRef.current) return
    setDetailEntry(entry)
  }

  const openManual = () => {
    setManualError(null)
    setManualOpen((prev) => !prev)
  }

  const clearManualIfClosing = () => {
    setManualOpen(false)
    setManualError(null)
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-4 pb-16 pt-5 sm:px-6 lg:px-8 lg:pb-12 lg:pt-7">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display text-[26px] font-semibold tracking-tight text-white sm:text-[30px]">My List</h1>
            <p className="mt-1 text-[13px] text-slate-400">
              One definitive ranking — <span className="text-slate-300">#1 is your favorite</span>. No tiers, no ties.
            </p>
          </div>
          <div className="hidden items-center gap-2 rounded-xl border border-white/[0.06] bg-white/[0.025] px-3 py-2 text-[11.5px] text-slate-400 sm:flex">
            <ListOrdered size={14} className="text-brand-300" />
            {counts.ALL} ranked {counts.ALL === 1 ? 'title' : 'titles'}
          </div>
        </div>

        <div className="mt-5 rounded-2xl border border-white/[0.07] bg-ink-850 p-3 shadow-card">
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              {searchPending || searchLoading ? (
                <Loader2
                  size={16}
                  className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 animate-spin text-brand-300"
                />
              ) : (
                <Search
                  size={16}
                  className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500"
                />
              )}
              <input
                ref={searchInputRef}
                type="text"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value)
                  if (manualOpen) setManualOpen(false)
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') handleClearSearch()
                  if (event.key === 'Enter' && trimmedQuery.length >= 2) {
                    setDebouncedQuery(trimmedQuery)
                    setSearchRetryKey((key) => key + 1)
                  }
                }}
                placeholder="Add anime or manga — search AniList…"
                aria-label="Search AniList to add anime or manga"
                className="field h-11 pl-10 pr-10 text-[13.5px]"
              />
              {query && (
                <button
                  type="button"
                  onClick={handleClearSearch}
                  aria-label="Clear search"
                  className="absolute right-2.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200"
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={openManual}
              className={cn(
                'btn-ghost h-11 shrink-0 px-4 text-[12.5px]',
                manualOpen && 'border-brand-400/30 bg-brand-500/10 text-brand-200',
              )}
            >
              {manualOpen ? <X size={14} /> : <Plus size={15} />}
              {manualOpen ? 'Close manual' : 'Add manually'}
            </button>
          </div>

          {manualOpen && (
            <form
              onSubmit={handleManualSubmit}
              className="mt-3 animate-fade-in rounded-2xl border border-white/[0.065] bg-white/[0.022] p-3.5 sm:p-4"
            >
              <div className="mb-3 flex items-center justify-between gap-2">
                <div>
                  <div className="text-[13px] font-medium text-slate-100">Add a manual entry</div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    For titles AniList doesn&apos;t list or private notes. Manual entries don&apos;t auto-sync.
                  </div>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="sm:col-span-3">
                  <label htmlFor="manual-title" className="mb-1.5 block text-[11px] font-medium text-slate-400">
                    Title
                  </label>
                  <input
                    id="manual-title"
                    type="text"
                    value={manual.title}
                    onChange={handleManualChange('title')}
                    placeholder="e.g. A favorite one-shot or a local manga"
                    maxLength={250}
                    className="field h-10"
                  />
                </div>
                <div>
                  <span className="mb-1.5 block text-[11px] font-medium text-slate-400">Type</span>
                  <div className="segmented flex h-10 w-full">
                    {['ANIME', 'MANGA'].map((type) => (
                      <button
                        key={type}
                        type="button"
                        onClick={() => setManual((prev) => ({ ...prev, media_type: type }))}
                        className={cn(
                          'segmented-btn flex-1 py-2',
                          manual.media_type === type && 'segmented-btn-active',
                        )}
                      >
                        {mediaLabel(type)}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label htmlFor="manual-status" className="mb-1.5 block text-[11px] font-medium text-slate-400">
                    Release status
                  </label>
                  <select
                    id="manual-status"
                    value={manual.status}
                    onChange={handleManualChange('status')}
                    className="field h-10 appearance-none py-0 text-[13px]"
                  >
                    <option value="FINISHED">Finished</option>
                    <option value="RELEASING">Releasing</option>
                    <option value="NOT_YET_RELEASED">Not yet released</option>
                    <option value="HIATUS">On hiatus</option>
                    <option value="CANCELLED">Cancelled</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="manual-total" className="mb-1.5 block text-[11px] font-medium text-slate-400">
                    Total {manual.media_type === 'MANGA' ? 'chapters' : 'episodes'}
                  </label>
                  <input
                    id="manual-total"
                    type="number"
                    min={1}
                    value={manual.total_units}
                    onChange={handleManualChange('total_units')}
                    placeholder="Optional"
                    className="field h-10"
                  />
                </div>
                <div>
                  <label htmlFor="manual-progress" className="mb-1.5 block text-[11px] font-medium text-slate-400">
                    Your progress
                  </label>
                  <input
                    id="manual-progress"
                    type="number"
                    min={0}
                    value={manual.progress}
                    onChange={handleManualChange('progress')}
                    placeholder="0"
                    className="field h-10"
                  />
                </div>
                <div>
                  <label htmlFor="manual-latest" className="mb-1.5 block text-[11px] font-medium text-slate-400">
                    Latest released
                  </label>
                  <input
                    id="manual-latest"
                    type="number"
                    min={0}
                    value={manual.latest_aired_unit}
                    onChange={handleManualChange('latest_aired_unit')}
                    placeholder="Defaults to total"
                    className="field h-10"
                  />
                </div>
              </div>
              {manualError && (
                <div
                  role="alert"
                  className="mt-3 flex items-start gap-2 rounded-xl border border-rose-400/20 bg-rose-500/[0.08] px-3 py-2 text-[12px] text-rose-100"
                >
                  <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-300" />
                  {manualError}
                </div>
              )}
              <div className="mt-4 flex items-center justify-end gap-2">
                <button type="button" onClick={clearManualIfClosing} className="btn-ghost h-9 px-3.5 text-[12px]">
                  Cancel
                </button>
                <button type="submit" disabled={manualSaving} className="btn-primary h-9 px-4 text-[12px]">
                  {manualSaving ? <Loader2 size={13} className="animate-spin" /> : <Plus size={14} />}
                  Add to list
                </button>
              </div>
            </form>
          )}

          {!manualOpen && searchActive && (
            <div className="mt-3 border-t border-white/[0.06] pt-3">
              <div className="mb-1.5 flex items-center justify-between gap-2 px-1">
                <span className="text-[11px] font-medium text-slate-500">
                  {searchPending || searchLoading ? 'Searching AniList…' : `AniList results for “${searchedQuery || trimmedQuery}”`}
                </span>
                {!searchPending && !searchLoading && !searchError && results.length > 0 && (
                  <span className="text-[10.5px] text-slate-600">Cached locally after first search</span>
                )}
              </div>

              {searchError ? (
                <div
                  role="alert"
                  className="flex flex-col items-start justify-between gap-2 rounded-xl border border-rose-400/20 bg-rose-500/[0.07] px-3.5 py-3 text-[12.5px] text-rose-100 sm:flex-row sm:items-center"
                >
                  <span className="flex items-start gap-2">
                    <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-300" />
                    {searchError}
                  </span>
                  <button
                    type="button"
                    onClick={() => setSearchRetryKey((key) => key + 1)}
                    className="btn-ghost h-8 shrink-0 px-3 text-[11.5px]"
                  >
                    Try again
                  </button>
                </div>
              ) : searchPending || searchLoading ? (
                <div className="space-y-1">
                  {[0, 1, 2].map((index) => (
                    <div key={index} className="flex items-center gap-3 px-2 py-2">
                      <div className="shimmer h-[62px] w-[44px] rounded-lg" />
                      <div className="flex-1 space-y-2">
                        <div className="shimmer h-3.5 w-2/5 rounded-full" />
                        <div className="shimmer h-3 w-3/5 rounded-full" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : results.length > 0 ? (
                <div className="max-h-[370px] space-y-0.5 overflow-y-auto pr-1">
                  {results.map((result) => {
                    const manualMatch =
                      result.anilist_id == null && existingTitles.has(String(result.title || '').trim().toLowerCase())
                    const inList = existingByAnilist.has(Number(result.anilist_id)) || manualMatch
                    return (
                      <SearchResultRow
                        key={result.anilist_id}
                        result={result}
                        inList={inList}
                        adding={addingId === result.anilist_id}
                        onAdd={handleAddResult}
                      />
                    )
                  })}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-white/[0.08] px-4 py-7 text-center">
                  <p className="text-[13px] text-slate-300">No titles found for “{searchedQuery || trimmedQuery}”.</p>
                  <p className="mt-1 text-[11.5px] text-slate-500">
                    Try a shorter title, the romaji name, or add it manually.
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="mb-3 mt-7 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-[17px] font-semibold tracking-tight text-white">Ranked list</h2>
            <p className="mt-0.5 text-[11.5px] text-slate-500">
              Drag a row to reorder, or click a rank number to jump to an exact position.
            </p>
          </div>
          <div className="segmented" role="tablist" aria-label="Filter list by media type">
            {[
              ['ALL', 'All'],
              ['ANIME', 'Anime'],
              ['MANGA', 'Manga'],
            ].map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={filter === value}
                onClick={() => setFilter(value)}
                className={cn('segmented-btn', filter === value && 'segmented-btn-active')}
              >
                {label}
                <span className={cn('ml-1 tabular-nums', filter === value ? 'text-brand-200' : 'text-slate-600')}>
                  {counts[value]}
                </span>
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <ListSkeleton />
        ) : loadError ? (
          <div
            role="alert"
            className="panel flex flex-col items-center px-6 py-12 text-center"
          >
            <AlertCircle size={24} className="text-rose-300" />
            <h3 className="mt-3 text-[15px] font-medium text-white">Couldn&apos;t load your list</h3>
            <p className="mt-1.5 max-w-md text-[12.5px] text-slate-400">{loadError}</p>
            <button
              type="button"
              onClick={() => {
                setLoading(true)
                fetchEntries()
              }}
              className="btn-ghost mt-4 h-9 px-4 text-[12.5px]"
            >
              Try again
            </button>
          </div>
        ) : entries.length === 0 ? (
          <div className="panel flex flex-col items-center px-6 py-14 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-brand-400/20 bg-brand-500/10 text-brand-200">
              <ListOrdered size={25} />
            </div>
            <h3 className="mt-4 font-display text-xl font-semibold text-white">Your ranking starts here</h3>
            <p className="mt-2 max-w-md text-[13px] leading-relaxed text-slate-400">
              Search AniList above to add your first anime or manga. Every title gets a strict numbered rank —
              easy to reorder later, by drag or by number.
            </p>
            <button type="button" onClick={focusSearch} className="btn-primary mt-5 h-10 px-4 text-[13px]">
              <Search size={14} /> Find your first title
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-white/[0.09] px-5 py-10 text-center">
            <p className="text-[13px] text-slate-300">
              No {filter === 'ANIME' ? 'anime' : 'manga'} in your list yet.
            </p>
            <button
              type="button"
              onClick={() => setFilter('ALL')}
              className="btn-ghost mt-3 h-8 px-3 text-[12px]"
            >
              Show all {counts.ALL} titles
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            {filtered.map((entry) => {
              const isDragging = draggingId === entry.id
              const isDragOver = dragOverId === entry.id && draggingId !== entry.id
              return (
                <div
                  key={entry.id}
                  draggable={savingRankId == null}
                  onDragStart={(event) => handleDragStart(event, entry)}
                  onDragOver={(event) => handleDragOver(event, entry)}
                  onDragLeave={(event) => handleDragLeave(event, entry)}
                  onDrop={(event) => handleDrop(event, entry)}
                  onDragEnd={handleDragEnd}
                  onClick={() => handleRowClick(entry)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      if (event.target === event.currentTarget) {
                        event.preventDefault()
                        handleRowClick(entry)
                      }
                    }
                  }}
                  className={cn(
                    'group relative flex cursor-pointer items-center gap-2 rounded-2xl border bg-ink-850 px-2.5 py-2.5 shadow-card transition-all duration-150 sm:gap-3 sm:px-4 sm:py-3',
                    isDragging
                      ? 'border-brand-400/30 opacity-40'
                      : isDragOver
                        ? 'border-brand-400/60 bg-brand-500/[0.06] shadow-glow ring-1 ring-brand-400/25'
                        : 'border-white/[0.06] hover:border-white/[0.13] hover:bg-ink-800',
                    savingRankId === entry.id && 'animate-pulse-soft',
                  )}
                >
                  <span
                    title="Drag to reorder"
                    className="flex h-9 w-4 shrink-0 cursor-grab items-center justify-center rounded-md text-slate-600 transition-colors group-hover:text-slate-400 active:cursor-grabbing sm:w-5"
                  >
                    <GripVertical size={16} />
                  </span>

                  <RankControl
                    entry={entry}
                    maxRank={entries.length}
                    disabled={savingRankId != null}
                    onSave={(nextRank) => handleRankSave(entry.id, nextRank)}
                  />

                  <Cover
                    src={entry.cover_image}
                    alt={entry.title}
                    mediaType={entry.media_type}
                    className="h-[64px] w-[46px] rounded-xl border border-white/[0.07] shadow-sm sm:h-[72px] sm:w-[52px]"
                    iconSize={18}
                  />

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <h3 className="line-clamp-1 text-[14px] font-medium text-slate-100 transition-colors group-hover:text-white sm:text-[15px]">
                        {entry.title}
                      </h3>
                      {entry.liked_notes && (
                        <span title="Has liked notes" className="hidden shrink-0 text-emerald-400/70 sm:inline-flex">
                          <ThumbsUp size={11} />
                        </span>
                      )}
                      {entry.disliked_notes && (
                        <span title="Has disliked notes" className="hidden shrink-0 text-rose-400/70 sm:inline-flex">
                          <ThumbsDown size={11} />
                        </span>
                      )}
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                      <span className={cn('chip px-2 py-0.5 text-[10px]', mediaClass(entry.media_type))}>
                        {mediaLabel(entry.media_type)}
                      </span>
                      <span className={cn('chip px-2 py-0.5 text-[10px]', statusClass(entry.status))}>
                        {statusLabel(entry.status)}
                      </span>
                      <span className="chip border border-brand-400/15 bg-brand-500/[0.08] px-2 py-0.5 text-[10px] text-brand-200">
                        {progressLabel(entry)}
                      </span>
                      {entry.genres?.length > 0 && (
                        <span className="hidden truncate text-[11px] text-slate-600 md:inline">
                          {entry.genres.slice(0, 2).join(' · ')}
                        </span>
                      )}
                    </div>
                  </div>

                  <ChevronRight
                    size={17}
                    className="shrink-0 text-slate-600 transition-all group-hover:translate-x-0.5 group-hover:text-slate-300"
                  />
                </div>
              )
            })}
          </div>
        )}
      </div>

      {detailEntry && (
        <EntryDetailModal
          entry={detailEntry}
          totalRanked={entries.length}
          onClose={() => setDetailEntry(null)}
          onSaved={refreshAll}
          onDeleted={refreshAll}
          notify={notify}
        />
      )}
    </div>
  )
}
