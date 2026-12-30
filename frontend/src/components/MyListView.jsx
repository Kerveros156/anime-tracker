import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  Check,
  ChevronRight,
  Film,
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
  categoryClass,
  categoryLabel,
  clampInt,
  cn,
  formatLabel,
  groupLabel,
  mediaClass,
  mediaLabel,
  partKindLabel,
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
  genres: '',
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
        className="h-9 w-14 shrink-0 rounded-lg border-[1.5px] border-brand-600 bg-paper-50 text-center font-display text-[20px] font-extrabold tabular-nums text-ink shadow-brand-rank"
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
      className="flex h-10 w-12 shrink-0 items-center justify-center rounded-lg font-display text-[21px] font-extrabold tabular-nums leading-none text-ink-500 transition-colors hover:bg-paper-200 hover:text-brand-600 disabled:opacity-50"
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
          className="flex items-center gap-3 rounded-xl border-[1.5px] border-ink/15 bg-paper-50 px-4 py-3"
        >
          <div className="shimmer h-8 w-5 rounded-md" />
          <div className="shimmer h-9 w-10 rounded-md" />
          <div className="shimmer h-[68px] w-12 rounded-lg" />
          <div className="flex-1 space-y-2">
            <div className="shimmer h-3.5 w-1/2 rounded-md" />
            <div className="shimmer h-3 w-2/3 rounded-md" />
          </div>
        </div>
      ))}
    </div>
  )
}

const SEARCH_TYPES = [
  ['ALL', 'All'],
  ['ANIME', 'Anime'],
  ['MANGA', 'Manga'],
]

const SPLIT_TYPES = [
  ['NON_ROMANCE', 'Non-Romance'],
  ['ROMANCE', 'Romance'],
]

function splitBucket(entry) {
  return entry?.category === 'ROMANCE' ? 'ROMANCE' : 'NON_ROMANCE'
}

// Romance search queries anime and manga separately. Alternate them so neither
// media type dominates the combined list while keeping each side's relevance.
function mergeRomanceResults(anime, manga) {
  const merged = []
  const seen = new Set()
  const max = Math.max(anime.length, manga.length)
  for (let index = 0; index < max && merged.length < 12; index += 1) {
    for (const item of [anime[index], manga[index]]) {
      if (!item) continue
      const id = Number(item.anilist_id)
      if (seen.has(id)) continue
      seen.add(id)
      merged.push(item)
      if (merged.length >= 12) break
    }
  }
  return merged
}

function searchCacheKey(query, type, romanceMode) {
  return `${romanceMode ? 'split' : 'single'}:${type}:${query.trim().toLowerCase()}`
}

function SearchResultRow({ result, inList, adding, onAdd }) {
  const unitText =
    result.media_type === 'MANGA'
      ? unitsSummary('MANGA', result.total_units) || (result.status === 'RELEASING' ? 'Publishing' : '')
      : unitsSummary('ANIME', result.total_units) ||
        (result.latest_aired_unit != null ? `${result.latest_aired_unit} aired` : '')
  const meta = [formatLabel(result.format), statusLabel(result.status), unitText].filter(Boolean)
  const groupedLabel = groupLabel(result.seasons, result.season_count)
  return (
    <div className="flex items-center gap-3 rounded-lg border-[1.5px] border-transparent px-2 py-2 transition-colors hover:border-ink/10 hover:bg-paper-100">
      <Cover
        src={result.cover_image}
        alt={result.title}
        mediaType={result.media_type}
        size="thumb"
        className="h-[62px] w-[44px] rounded-md border-[1.5px] border-ink/60"
        iconSize={16}
      />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13.5px] font-semibold text-ink">{result.title}</span>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] text-ink-500">
          <span className={cn('chip px-1.5 py-0.5 text-[9.5px]', mediaClass(result.media_type))}>
            {mediaLabel(result.media_type)}
          </span>
          {groupedLabel && (
            <span
              className="chip border-brand-600/30 bg-brand-50 px-1.5 py-0.5 text-[9.5px] text-brand-700"
              title="TV seasons and movies in this series are grouped into one result"
            >
              {groupedLabel}
            </span>
          )}
          <span>{meta.join(' · ')}</span>
          {result.season_year && <span>· {result.season_year}</span>}
        </div>
        {result.genres?.length > 0 && (
          <div className="mt-1 truncate text-[11px] text-ink-500">{result.genres.slice(0, 4).join(', ')}</div>
        )}
      </div>
      <button
        type="button"
        onClick={() => onAdd(result)}
        disabled={inList || adding}
        className={cn(
          'h-9 shrink-0 px-3 text-[12px]',
          inList
            ? 'btn cursor-default border-emerald-700/25 bg-emerald-600/10 text-emerald-800 opacity-100 shadow-none'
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

export default function MyListView({ refreshKey, onDataChanged, notify, romanceMode = false }) {
  const [entries, setEntries] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [filter, setFilter] = useState('ALL')

  const tabs = romanceMode ? SPLIT_TYPES : SEARCH_TYPES
  const activeFilter = tabs.some(([value]) => value === filter) ? filter : tabs[0][0]

  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [searchedQuery, setSearchedQuery] = useState('')
  const [searchedType, setSearchedType] = useState(tabs[0][0])
  const [searchedMode, setSearchedMode] = useState(romanceMode)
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
  const searchCacheRef = useRef(new Map())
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

  useEffect(() => {
    if (filter !== activeFilter) setFilter(activeFilter)
  }, [filter, activeFilter])

  // Debounce typing before hitting the cached AniList search endpoint.
  useEffect(() => {
    const trimmed = query.trim()
    if (trimmed.length < 2) {
      setDebouncedQuery('')
      return undefined
    }
    const timer = window.setTimeout(() => setDebouncedQuery(trimmed), 350)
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
    const typeKey = activeFilter
    const mode = romanceMode
    const cacheKey = searchCacheKey(debouncedQuery, typeKey, mode)
    const cached = searchCacheRef.current.get(cacheKey)
    if (cached) {
      setResults(cached)
      setSearchedQuery(debouncedQuery)
      setSearchedType(typeKey)
      setSearchedMode(mode)
      setSearchError(null)
      setSearchLoading(false)
      return undefined
    }
    const controller = new AbortController()
    setSearchLoading(true)
    setSearchError(null)
    const fetchResults = async () => {
      if (mode && typeKey === 'ROMANCE') {
        const [anime, manga] = await Promise.allSettled([
          api.searchAniList({
            query: debouncedQuery,
            mediaType: 'ANIME',
            genre: 'Romance',
            perPage: 8,
            signal: controller.signal,
          }),
          api.searchAniList({
            query: debouncedQuery,
            mediaType: 'MANGA',
            genre: 'Romance',
            perPage: 8,
            signal: controller.signal,
          }),
        ])
        if (anime.status === 'rejected' && manga.status === 'rejected') {
          throw anime.reason
        }
        return mergeRomanceResults(
          anime.status === 'fulfilled' && Array.isArray(anime.value.results) ? anime.value.results : [],
          manga.status === 'fulfilled' && Array.isArray(manga.value.results) ? manga.value.results : [],
        )
      }
      if (mode) {
        const data = await api.searchAniList({
          query: debouncedQuery,
          excludeGenre: 'Romance',
          perPage: 8,
          signal: controller.signal,
        })
        return Array.isArray(data.results) ? data.results : []
      }
      const data = await api.searchAniList({
        query: debouncedQuery,
        mediaType: typeKey === 'ALL' ? undefined : typeKey,
        perPage: 8,
        signal: controller.signal,
      })
      return Array.isArray(data.results) ? data.results : []
    }
    fetchResults()
      .then((list) => {
        if (controller.signal.aborted) return
        searchCacheRef.current.set(cacheKey, list)
        if (searchCacheRef.current.size > 40) {
          searchCacheRef.current.delete(searchCacheRef.current.keys().next().value)
        }
        setResults(list)
        setSearchedQuery(debouncedQuery)
        setSearchedType(typeKey)
        setSearchedMode(mode)
        setSearchLoading(false)
      })
      .catch((err) => {
        if (err?.name === 'AbortError') return
        setSearchError(err?.message || 'AniList search failed. Check your connection and try again.')
        setResults([])
        setSearchedQuery(debouncedQuery)
        setSearchedType(typeKey)
        setSearchedMode(mode)
        setSearchLoading(false)
      })
    return () => controller.abort()
  }, [debouncedQuery, activeFilter, romanceMode, searchRetryKey])

  const trimmedQuery = query.trim()
  const searchActive = trimmedQuery.length >= 2
  const searchPending =
    searchActive &&
    (searchLoading ||
      debouncedQuery !== trimmedQuery ||
      searchedQuery !== trimmedQuery ||
      searchedType !== activeFilter ||
      searchedMode !== romanceMode)

  const handleSearchTypeChange = (value) => {
    if (value === activeFilter) return
    setFilter(value)
    if (manualOpen) setManualOpen(false)
    const trimmed = query.trim()
    if (trimmed.length >= 2) {
      // Switching tabs updates both the list and search immediately.
      setDebouncedQuery(trimmed)
    } else {
      setSearchedType(value)
      setSearchedMode(romanceMode)
    }
  }

  const retrySearch = () => {
    searchCacheRef.current.delete(searchCacheKey(debouncedQuery, activeFilter, romanceMode))
    setSearchRetryKey((key) => key + 1)
  }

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

  const counts = useMemo(() => {
    if (romanceMode) {
      return {
        NON_ROMANCE: entries.filter((entry) => splitBucket(entry) === 'NON_ROMANCE').length,
        ROMANCE: entries.filter((entry) => splitBucket(entry) === 'ROMANCE').length,
      }
    }
    return {
      ALL: entries.length,
      ANIME: entries.filter((entry) => entry.media_type === 'ANIME').length,
      MANGA: entries.filter((entry) => entry.media_type === 'MANGA').length,
    }
  }, [entries, romanceMode])

  const filtered = useMemo(() => {
    if (romanceMode) return entries.filter((entry) => splitBucket(entry) === activeFilter)
    return entries.filter((entry) => activeFilter === 'ALL' || entry.media_type === activeFilter)
  }, [entries, activeFilter, romanceMode])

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
      const listSuffix =
        romanceMode && created.category ? ` in ${categoryLabel(created.category)}` : ''
      notify?.(`Added “${created.title}” at rank #${created.rank_position}${listSuffix}.`, 'success')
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
    const genres = manual.genres
      .split(',')
      .map((genre) => genre.trim())
      .filter(Boolean)
    try {
      const payload = {
        title,
        media_type: manual.media_type,
        status: manual.status,
        total_units: toNumberOrNull(manual.total_units),
        latest_aired_unit: toNumberOrNull(manual.latest_aired_unit),
        progress: toNumberOrNull(manual.progress) ?? 0,
      }
      if (genres.length > 0) payload.genres = genres
      const created = await api.addEntry(payload)
      const listSuffix =
        romanceMode && created.category ? ` in ${categoryLabel(created.category)}` : ''
      notify?.(
        `Added “${created.title}” manually at rank #${created.rank_position}${listSuffix}.`,
        'success',
      )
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
    const moving = entries.find((entry) => entry.id === entryId)
    if (!moving) return
    const scopeId = splitBucket(moving)
    const ordered = [...entries]
      .filter((entry) => !romanceMode || splitBucket(entry) === scopeId)
      .sort((a, b) => (a.rank_position ?? 9999) - (b.rank_position ?? 9999))
    if (ordered.length === 0) return
    const targetRank = clampInt(requestedRank, 1, ordered.length)
    if (targetRank === moving.rank_position) return

    const rest = ordered.filter((entry) => entry.id !== entryId)
    rest.splice(targetRank - 1, 0, moving)
    const nextRanks = new Map(rest.map((entry, index) => [entry.id, index + 1]))
    setEntries((prev) =>
      prev.map((entry) =>
        nextRanks.has(entry.id) ? { ...entry, rank_position: nextRanks.get(entry.id) } : entry,
      ),
    )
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
      <div className="mx-auto w-full max-w-5xl px-4 pb-16 pt-6 sm:px-6 lg:px-8 lg:pb-12 lg:pt-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="eyebrow flex items-center gap-2">
              <span className="h-px w-5 bg-brand-600" />
              The ledger
            </div>
            <h1 className="mt-2 font-display text-[32px] font-extrabold leading-none tracking-tight text-ink sm:text-[38px]">
              My List
            </h1>
            {romanceMode ? (
              <p className="mt-2.5 max-w-2xl text-[13px] text-ink-600">
                Two separate rankings —{' '}
                <span className="font-semibold text-ink">Romance</span> and{' '}
                <span className="font-semibold text-ink">Non-Romance</span>. Each list starts at #1 on its own, with
                anime and manga combined inside each list. They are never compared across lists.
              </p>
            ) : (
              <p className="mt-2.5 text-[13px] text-ink-600">
                One definitive ranking — <span className="font-semibold text-ink">#1 is your favorite</span>. No
                tiers, no ties.
              </p>
            )}
          </div>
          <div className="hidden items-center gap-2 rounded-lg border-[1.5px] border-dashed border-ink/25 bg-paper-50 px-3 py-2 font-mono text-[10.5px] font-medium uppercase tracking-wider text-ink-600 sm:flex">
            <ListOrdered size={14} className="text-brand-600" />
            {romanceMode
              ? `${counts.ROMANCE} romance · ${counts.NON_ROMANCE} non-romance`
              : `${entries.length} ranked ${entries.length === 1 ? 'title' : 'titles'}`}
          </div>
        </div>

        <div className="mt-5 rounded-2xl border-[1.5px] border-ink/25 bg-paper-50 p-3 shadow-soft">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 px-0.5">
            <div
              className="segmented"
              role="group"
              aria-label={
                romanceMode
                  ? 'Filter list and search results by ranking list'
                  : 'Filter list and search results by media type'
              }
            >
              {tabs.map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={activeFilter === value}
                  onClick={() => handleSearchTypeChange(value)}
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
            <span className="hidden font-mono text-[9.5px] uppercase tracking-wider text-ink-400 sm:inline">
              Filters list &amp; search
            </span>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              {searchPending || searchLoading ? (
                <Loader2
                  size={16}
                  className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 animate-spin text-brand-600"
                />
              ) : (
                <Search
                  size={16}
                  className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-500"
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
                placeholder={
                  romanceMode
                    ? activeFilter === 'ROMANCE'
                      ? 'Add romance anime or manga — search AniList…'
                      : 'Add non-romance anime or manga — search AniList…'
                    : 'Add anime or manga — search AniList…'
                }
                aria-label={
                  romanceMode
                    ? `Search AniList for ${categoryLabel(activeFilter).toLowerCase()} anime and manga`
                    : 'Search AniList to add anime or manga'
                }
                className="field h-11 pl-10 pr-10 text-[13.5px]"
              />
              {query && (
                <button
                  type="button"
                  onClick={handleClearSearch}
                  aria-label="Clear search"
                  className="absolute right-2.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-ink-500 transition-colors hover:bg-paper-200 hover:text-ink"
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={openManual}
              className={cn('h-11 shrink-0 px-4 text-[12px]', manualOpen ? 'btn-ink' : 'btn-ghost')}
            >
              {manualOpen ? <X size={14} /> : <Plus size={15} />}
              {manualOpen ? 'Close manual' : 'Add manually'}
            </button>
          </div>

          {manualOpen && (
            <form
              onSubmit={handleManualSubmit}
              className="mt-3 animate-fade-in rounded-xl border-[1.5px] border-dashed border-ink/25 bg-paper-100 p-3.5 sm:p-4"
            >
              <div className="mb-3 flex items-center justify-between gap-2">
                <div>
                  <div className="font-display text-[14px] font-bold text-ink">Add a manual entry</div>
                  <div className="mt-0.5 text-[11px] text-ink-500">
                    For titles AniList doesn&apos;t list or private notes. Manual entries don&apos;t auto-sync.
                  </div>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="sm:col-span-3">
                  <label
                    htmlFor="manual-title"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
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
                  <span className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600">
                    Type
                  </span>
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
                  <label
                    htmlFor="manual-status"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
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
                  <label
                    htmlFor="manual-total"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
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
                  <label
                    htmlFor="manual-progress"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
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
                  <label
                    htmlFor="manual-latest"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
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
                <div className="sm:col-span-3">
                  <label
                    htmlFor="manual-genres"
                    className="mb-1.5 block font-mono text-[9.5px] font-semibold uppercase tracking-wider text-ink-600"
                  >
                    Genres
                  </label>
                  <input
                    id="manual-genres"
                    type="text"
                    value={manual.genres}
                    onChange={handleManualChange('genres')}
                    placeholder={
                      romanceMode
                        ? 'Comma separated — include Romance to put it in the Romance list'
                        : 'Comma separated, e.g. Action, Romance'
                    }
                    maxLength={200}
                    className="field h-10"
                  />
                  {romanceMode && (
                    <p className="mt-1 text-[10.5px] text-ink-500">
                      The Romance split files titles by genre: include <strong>Romance</strong> for the Romance list,
                      otherwise it goes to Non-Romance.
                    </p>
                  )}
                </div>
              </div>
              {manualError && (
                <div
                  role="alert"
                  className="mt-3 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3 py-2 text-[12px] text-rose-950"
                >
                  <AlertCircle size={14} className="mt-0.5 shrink-0 text-rose-700" />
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
            <div className="mt-3 border-t border-ink/15 pt-3">
              <div className="mb-1.5 flex items-center justify-between gap-2 px-1">
                <span className="font-mono text-[10px] font-medium uppercase tracking-wider text-ink-500">
                  {searchPending || searchLoading
                    ? 'Searching AniList…'
                    : (() => {
                        const scope = searchedMode
                          ? searchedType === 'ROMANCE'
                            ? 'romance '
                            : 'non-romance '
                          : searchedType === 'ALL'
                            ? ''
                            : `${searchedType.toLowerCase()} `
                        return `AniList ${scope}results for “${searchedQuery || trimmedQuery}”`
                      })()}
                </span>
                {!searchPending && !searchLoading && !searchError && results.length > 0 && (
                  <span className="hidden font-mono text-[9.5px] uppercase tracking-wider text-ink-400 sm:inline">
                    Cached locally after first search
                  </span>
                )}
              </div>

              {searchError ? (
                <div
                  role="alert"
                  className="flex flex-col items-start justify-between gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-3 text-[12.5px] text-rose-950 sm:flex-row sm:items-center"
                >
                  <span className="flex items-start gap-2">
                    <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-700" />
                    {searchError}
                  </span>
                  <button
                    type="button"
                    onClick={retrySearch}
                    className="btn-ghost h-8 shrink-0 px-3 text-[11.5px]"
                  >
                    Try again
                  </button>
                </div>
              ) : searchPending || searchLoading ? (
                <div className="space-y-1">
                  {[0, 1, 2].map((index) => (
                    <div key={index} className="flex items-center gap-3 px-2 py-2">
                      <div className="shimmer h-[62px] w-[44px] rounded-md" />
                      <div className="flex-1 space-y-2">
                        <div className="shimmer h-3.5 w-2/5 rounded-md" />
                        <div className="shimmer h-3 w-3/5 rounded-md" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : results.length > 0 ? (
                <div className="max-h-[370px] space-y-0.5 overflow-y-auto pr-1">
                  {results.map((result) => {
                    const manualMatch =
                      result.anilist_id == null && existingTitles.has(String(result.title || '').trim().toLowerCase())
                    const anySeasonListed = Array.isArray(result.season_ids)
                      ? result.season_ids.some((id) => existingByAnilist.has(Number(id)))
                      : false
                    const inList =
                      existingByAnilist.has(Number(result.anilist_id)) || anySeasonListed || manualMatch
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
                <div className="rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 px-4 py-7 text-center">
                  <p className="text-[13px] font-medium text-ink-800">
                    No{' '}
                    {searchedMode
                      ? searchedType === 'ROMANCE'
                        ? 'romance titles'
                        : 'non-romance titles'
                      : searchedType === 'ANIME'
                        ? 'anime'
                        : searchedType === 'MANGA'
                          ? 'manga'
                          : 'titles'}{' '}
                    found for “{searchedQuery || trimmedQuery}”.
                  </p>
                  <p className="mt-1 text-[11.5px] text-ink-500">
                    {searchedMode
                      ? `Try the ${categoryLabel(
                          searchedType === 'ROMANCE' ? 'NON_ROMANCE' : 'ROMANCE',
                        )} tab, or a different title.`
                      : searchedType !== 'ALL'
                        ? 'Try switching the filter to All, or a different title.'
                        : 'Try a shorter title, the romaji name, or add it manually.'}
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="mb-3 mt-7 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-[20px] font-extrabold tracking-tight text-ink">Ranked list</h2>
            <p className="mt-0.5 text-[11.5px] text-ink-500">
              Drag a row to reorder, or click a rank number to jump to an exact position.
            </p>
          </div>
          {romanceMode ? (
            <div className="font-mono text-[10px] font-medium uppercase tracking-wider text-ink-500">
              {categoryLabel(activeFilter)} ranking · {filtered.length} {filtered.length === 1 ? 'title' : 'titles'}
            </div>
          ) : (
            activeFilter !== 'ALL' && (
              <div className="font-mono text-[10px] font-medium uppercase tracking-wider text-ink-500">
                Showing {filtered.length} of {entries.length} · {mediaLabel(activeFilter).toLowerCase()} only
              </div>
            )
          )}
        </div>

        {loading ? (
          <ListSkeleton />
        ) : loadError ? (
          <div role="alert" className="panel flex flex-col items-center px-6 py-12 text-center">
            <AlertCircle size={24} className="text-brand-600" />
            <h3 className="mt-3 font-display text-[17px] font-bold text-ink">Couldn&apos;t load your list</h3>
            <p className="mt-1.5 max-w-md text-[12.5px] text-ink-600">{loadError}</p>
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
            <div className="seal h-14 w-14 -rotate-3 text-[15px]">
              <ListOrdered size={25} />
            </div>
            <h3 className="mt-4 font-display text-[22px] font-extrabold tracking-tight text-ink">
              Your ranking starts here
            </h3>
            <p className="mt-2 max-w-md text-[13px] leading-relaxed text-ink-600">
              Search AniList above to add your first anime or manga. Every title gets a strict numbered rank —
              easy to reorder later, by drag or by number.
            </p>
            <button type="button" onClick={focusSearch} className="btn-primary mt-5 h-10 px-4 text-[13px]">
              <Search size={14} /> Find your first title
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="rounded-2xl border-[1.5px] border-dashed border-ink/25 bg-paper-50 px-5 py-10 text-center">
            <p className="text-[13px] text-ink-700">
              No{' '}
              {romanceMode
                ? categoryLabel(activeFilter).toLowerCase()
                : activeFilter === 'ANIME'
                  ? 'anime'
                  : 'manga'}{' '}
              titles in your list yet.
            </p>
            {romanceMode ? (
              <button
                type="button"
                onClick={() => handleSearchTypeChange(activeFilter === 'ROMANCE' ? 'NON_ROMANCE' : 'ROMANCE')}
                className="btn-ghost mt-3 h-8 px-3 text-[12px]"
              >
                Show {categoryLabel(activeFilter === 'ROMANCE' ? 'NON_ROMANCE' : 'ROMANCE')} list
              </button>
            ) : (
              <button
                type="button"
                onClick={() => handleSearchTypeChange('ALL')}
                className="btn-ghost mt-3 h-8 px-3 text-[12px]"
              >
                Show all {counts.ALL} titles
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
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
                    'group relative flex cursor-pointer items-center gap-2 rounded-xl border-[1.5px] border-ink/20 bg-paper-50 px-2.5 py-2.5 shadow-card transition-all duration-150 sm:gap-3 sm:px-4 sm:py-3',
                    isDragging
                      ? 'border-brand-600/40 opacity-40'
                      : isDragOver
                        ? 'border-brand-600 bg-brand-50 shadow-ink-lg'
                        : 'hover:-translate-y-px hover:border-ink hover:shadow-ink',
                    savingRankId === entry.id && 'animate-pulse-soft',
                  )}
                >
                  <span
                    title="Drag to reorder"
                    className="flex h-9 w-4 shrink-0 cursor-grab items-center justify-center rounded-md text-ink-400 transition-colors group-hover:text-ink-600 active:cursor-grabbing sm:w-5"
                  >
                    <GripVertical size={16} />
                  </span>

                  <RankControl
                    entry={entry}
                    maxRank={romanceMode ? filtered.length : entries.length}
                    disabled={savingRankId != null}
                    onSave={(nextRank) => handleRankSave(entry.id, nextRank)}
                  />

                  <Cover
                    src={entry.cover_image}
                    alt={entry.title}
                    mediaType={entry.media_type}
                    size="thumb"
                    className="h-[68px] w-[48px] rounded-lg border-[1.5px] border-ink/70 shadow-frame sm:h-[78px] sm:w-[54px]"
                    iconSize={18}
                  />

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <h3 className="line-clamp-1 text-[14px] font-semibold text-ink sm:text-[15.5px]">
                        {entry.title}
                      </h3>
                      {entry.liked_notes && (
                        <span title="Has liked notes" className="hidden shrink-0 text-emerald-700 sm:inline-flex">
                          <ThumbsUp size={11} />
                        </span>
                      )}
                      {entry.disliked_notes && (
                        <span title="Has disliked notes" className="hidden shrink-0 text-rose-700 sm:inline-flex">
                          <ThumbsDown size={11} />
                        </span>
                      )}
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                      <span className={cn('chip px-2 py-0.5 text-[9.5px]', mediaClass(entry.media_type))}>
                        {mediaLabel(entry.media_type)}
                      </span>
                      <span className={cn('chip px-2 py-0.5 text-[9.5px]', statusClass(entry.status))}>
                        {statusLabel(entry.status)}
                      </span>
                      <span className="chip border-brand-600/35 bg-paper-100 px-2 py-0.5 text-[9.5px] text-brand-800">
                        {progressLabel(entry)}
                      </span>
                      {entry.season_ids?.length > 1 && (
                        <span
                          title="Episode total and progress cover every linked season and movie in this series"
                          className="chip border-brand-600/35 bg-brand-50 px-2 py-0.5 text-[9.5px] text-brand-800"
                        >
                          {groupLabel(entry.seasons, entry.season_ids.length)}
                        </span>
                      )}
                      {entry.genres?.length > 0 && (
                        <span className="hidden truncate text-[11px] text-ink-500 md:inline">
                          {entry.genres.slice(0, 2).join(' · ')}
                        </span>
                      )}
                    </div>
                    {entry.seasons?.length > 1 && (
                      <div className="mt-1.5 flex flex-wrap items-center gap-1" aria-label="Season, movie and special completion">
                        {entry.seasons.map((season, index) => {
                          const unlocked = index === 0 || entry.seasons[index - 1]?.completed
                          const isMovie = season.format === 'MOVIE'
                          const isSpecial = season.format === 'SPECIAL'
                          const kind = partKindLabel(season, index, entry.seasons)
                          const seasonNumber =
                            isMovie || isSpecial ? null : Number(kind.replace(/\D/g, '')) || index + 1
                          return (
                            <span
                              key={season.anilist_id ?? index}
                              title={`${kind}${season.title ? ` — ${season.title}` : ''}: ${
                                season.completed
                                  ? 'seen'
                                  : `${season.progress ?? 0}/${season.episodes ?? '?'} episodes`
                              }`}
                              className={cn(
                                'inline-flex h-4 min-w-4 items-center justify-center rounded border px-1 font-mono text-[9px] font-bold leading-none',
                                season.completed
                                  ? 'border-emerald-700/35 bg-emerald-600/15 text-emerald-800'
                                  : unlocked
                                    ? 'border-brand-600/35 bg-brand-50 text-brand-800'
                                    : 'border-ink/15 bg-paper-100 text-ink-400',
                              )}
                            >
                              {season.completed ? (
                                <Check size={9} strokeWidth={3} />
                              ) : isMovie ? (
                                <Film size={8} strokeWidth={2.5} />
                              ) : isSpecial ? (
                                <span className="text-[7.5px] leading-none">SP</span>
                              ) : (
                                seasonNumber
                              )}
                            </span>
                          )
                        })}
                      </div>
                    )}
                  </div>

                  <ChevronRight
                    size={17}
                    className="shrink-0 text-ink-400 transition-all group-hover:translate-x-0.5 group-hover:text-brand-600"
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
          totalRanked={
            romanceMode
              ? entries.filter((entry) => splitBucket(entry) === splitBucket(detailEntry)).length
              : entries.length
          }
          rankScope={romanceMode ? categoryLabel(splitBucket(detailEntry)) : null}
          onClose={() => setDetailEntry(null)}
          onSaved={refreshAll}
          onDeleted={refreshAll}
          notify={notify}
        />
      )}
    </div>
  )
}
