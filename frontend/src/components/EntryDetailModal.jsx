import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  CalendarClock,
  Check,
  ExternalLink,
  Loader2,
  Lock,
  Minus,
  Plus,
  Save,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api'
import {
  categoryClass,
  clampInt,
  cn,
  computeBehind,
  groupLabel,
  isMoviePart,
  isSpecialPart,
  mediaClass,
  mediaLabel,
  nextReleaseInfo,
  partKindLabel,
  progressLabel,
  statusClass,
  statusLabel,
  UNIT_LABELS,
} from '../lib/format'
import Cover from './Cover'

function normalizeSeasonFormat(value) {
  const format = String(value || 'TV').toUpperCase()
  return format === 'MOVIE' || format === 'SPECIAL' ? format : 'TV'
}

function normalizeSeasonDrafts(seasons) {
  if (!Array.isArray(seasons)) return []
  return seasons.map((season, index) => ({
    anilist_id: season.anilist_id,
    title: season.title || `Season ${index + 1}`,
    format: normalizeSeasonFormat(season.format),
    episodes:
      season.episodes != null && Number.isFinite(Number(season.episodes))
        ? Number(season.episodes)
        : null,
    latest_aired_unit:
      season.latest_aired_unit != null && Number.isFinite(Number(season.latest_aired_unit))
        ? Number(season.latest_aired_unit)
        : null,
    progress: Math.max(0, Number(season.progress) || 0),
    completed: Boolean(season.completed),
  }))
}

function episodeWord(count) {
  return Number(count) === 1 ? 'episode' : 'episodes'
}

function seasonSnapshot(seasons) {
  return (seasons || [])
    .map((season) => `${season.anilist_id}:${season.progress}:${season.completed ? 1 : 0}`)
    .join('|')
}

export default function EntryDetailModal({
  entry,
  totalRanked,
  rankScope,
  onClose,
  onSaved,
  onDeleted,
  notify,
}) {
  const [progressDraft, setProgressDraft] = useState(String(entry.progress ?? 0))
  const [completed, setCompleted] = useState(Boolean(entry.user_completed))
  const [seasonsDraft, setSeasonsDraft] = useState(() => normalizeSeasonDrafts(entry.seasons))
  const [liked, setLiked] = useState(entry.liked_notes || '')
  const [disliked, setDisliked] = useState(entry.disliked_notes || '')
  const [romanceOverride, setRomanceOverride] = useState(entry.romance_override ?? '')
  const [chapterDraft, setChapterDraft] = useState(String(entry.latest_aired_unit ?? ''))
  const [chapterDate, setChapterDate] = useState(entry.next_chapter_date ?? '')
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState(null)
  const panelRef = useRef(null)

  const baselineSeasons = normalizeSeasonDrafts(entry.seasons)
  const hasSeasons = baselineSeasons.length > 1

  useEffect(() => {
    setProgressDraft(String(entry.progress ?? 0))
    setCompleted(Boolean(entry.user_completed))
    setSeasonsDraft(normalizeSeasonDrafts(entry.seasons))
    setLiked(entry.liked_notes || '')
    setDisliked(entry.disliked_notes || '')
    setRomanceOverride(entry.romance_override ?? '')
    setChapterDraft(String(entry.latest_aired_unit ?? ''))
    setChapterDate(entry.next_chapter_date ?? '')
    setError(null)
  }, [
    entry.id,
    entry.progress,
    entry.user_completed,
    entry.liked_notes,
    entry.disliked_notes,
    entry.romance_override,
    entry.latest_aired_unit,
    entry.next_chapter_date,
    entry.seasons,
  ])

  useEffect(() => {
    if (!hasSeasons) return
    setCompleted(seasonsDraft.length > 0 && seasonsDraft.every((season) => season.completed))
  }, [hasSeasons, seasonsDraft])

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !saving && !deleting) onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose, saving, deleting])

  useEffect(() => {
    panelRef.current?.focus()
  }, [])

  const units = UNIT_LABELS[entry.media_type] || UNIT_LABELS.ANIME
  const max = entry.total_units ?? undefined
  const nextRelease = nextReleaseInfo(entry)
  const behind = computeBehind(entry)
  const anilistUrl =
    entry.anilist_id != null
      ? `https://anilist.co/${entry.media_type === 'MANGA' ? 'manga' : 'anime'}/${entry.anilist_id}`
      : null
  const notesChanged =
    (liked.trim() || '') !== (entry.liked_notes || '').trim() ||
    (disliked.trim() || '') !== (entry.disliked_notes || '').trim()
  const placementChanged = Boolean(rankScope) && romanceOverride !== (entry.romance_override ?? '')
  const isManga = entry.media_type === 'MANGA'
  const chapterCountChanged = isManga && chapterDraft !== String(entry.latest_aired_unit ?? '')
  const chapterDateChanged = isManga && chapterDate !== (entry.next_chapter_date ?? '')
  const seasonsChanged =
    hasSeasons && seasonSnapshot(seasonsDraft) !== seasonSnapshot(baselineSeasons)
  const draftSeasonProgress = seasonsDraft.reduce((sum, season) => sum + Number(season.progress || 0), 0)
  const draftSeasonTotal =
    seasonsDraft.length > 0 && seasonsDraft.every((season) => season.episodes != null)
      ? seasonsDraft.reduce((sum, season) => sum + Number(season.episodes || 0), 0)
      : entry.total_units
  const headerProgressLabel = hasSeasons
    ? `Ep ${draftSeasonProgress}${draftSeasonTotal != null ? ` / ${draftSeasonTotal}` : ''}`
    : progressLabel(entry)
  const headerCompleted = hasSeasons ? completed : Boolean(entry.user_completed)
  const hasChanges = hasSeasons
    ? completed !== Boolean(entry.user_completed) || seasonsChanged || notesChanged || placementChanged
    : clampInt(progressDraft, 0, max) !== Number(entry.progress || 0) ||
      completed !== Boolean(entry.user_completed) ||
      notesChanged || placementChanged || chapterCountChanged || chapterDateChanged

  const stepProgress = (delta) => {
    const next = clampInt(String(clampInt(progressDraft, 0, max) + delta), 0, max)
    setProgressDraft(String(next))
  }

  const normalizeDraft = () => {
    setProgressDraft(String(clampInt(progressDraft, 0, max)))
  }

  const resetSeasonsAfter = (list, index) => {
    for (let position = index + 1; position < list.length; position += 1) {
      list[position] = { ...list[position], progress: 0, completed: false }
    }
  }

  const setSeasonProgress = (index, value) => {
    setSeasonsDraft((prev) => {
      const next = prev.map((season) => ({ ...season }))
      const season = next[index]
      if (!season) return prev
      const episodes = season.episodes
      const progress = clampInt(value, 0, episodes ?? undefined)
      season.progress = progress
      if (episodes != null && episodes > 0 && progress >= episodes) {
        season.completed = true
      } else {
        season.completed = false
        resetSeasonsAfter(next, index)
      }
      return next
    })
  }

  const toggleSeasonCompleted = (index, checked) => {
    setSeasonsDraft((prev) => {
      const next = prev.map((season) => ({ ...season }))
      const season = next[index]
      if (!season) return prev
      if (checked) {
        if (season.episodes != null) season.progress = season.episodes
        else if (season.latest_aired_unit != null) season.progress = Math.max(season.progress, season.latest_aired_unit)
        season.completed = true
      } else {
        season.completed = false
        if (season.episodes != null) season.progress = Math.max(0, Math.min(season.progress, season.episodes - 1))
        else season.progress = 0
        resetSeasonsAfter(next, index)
      }
      return next
    })
  }

  const toggleCompleted = () => {
    const next = !completed
    setCompleted(next)
    if (hasSeasons) {
      setSeasonsDraft((prev) =>
        prev.map((season) => {
          if (next) {
            const full = season.episodes ?? season.latest_aired_unit ?? season.progress
            return { ...season, progress: Math.max(0, Number(full) || 0), completed: true }
          }
          return { ...season, progress: 0, completed: false }
        }),
      )
      return
    }
    if (next && max != null) setProgressDraft(String(max))
  }

  const handleSave = async () => {
    if (saving || deleting) return
    setSaving(true)
    setError(null)
    const progress = clampInt(progressDraft, 0, max)
    const payload = {
      liked_notes: liked.trim() ? liked : null,
      disliked_notes: disliked.trim() ? disliked : null,
    }
    if (completed !== Boolean(entry.user_completed)) payload.user_completed = completed
    if (placementChanged) payload.romance_override = romanceOverride || null
    if (chapterCountChanged) payload.latest_aired_unit = chapterDraft === '' ? null : Number(chapterDraft)
    if (chapterDateChanged) payload.next_chapter_date = chapterDate || null
    if (seasonsChanged) {
      payload.seasons = seasonsDraft.map((season) => ({
        anilist_id: season.anilist_id,
        progress: season.progress,
        completed: season.completed,
      }))
    } else if (!hasSeasons) {
      payload.progress = progress
    }
    try {
      const updated = await api.updateEntry(entry.id, payload)
      notify?.(`Saved “${entry.title}”.`, 'success')
      onSaved?.(updated)
      onClose()
    } catch (err) {
      setError(err?.message || 'Could not save changes.')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (saving || deleting) return
    const ok = window.confirm(
      `Remove “${entry.title}” from your list? Entries below it will shift up to keep ranks contiguous.`,
    )
    if (!ok) return
    setDeleting(true)
    setError(null)
    try {
      await api.deleteEntry(entry.id)
      notify?.(`Removed “${entry.title}” from your list.`, 'success')
      onDeleted?.(entry)
      onClose()
    } catch (err) {
      setError(err?.message || 'Could not remove this entry.')
      setDeleting(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto bg-ink-950/70 p-3 sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving && !deleting) onClose()
      }}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="entry-modal-title"
        className="relative my-auto w-full max-w-2xl animate-scale-in rounded-2xl border-2 border-ink bg-paper-50 shadow-float outline-none"
      >
        <button
          type="button"
          onClick={onClose}
          disabled={saving || deleting}
          className="icon-btn absolute right-4 top-4 z-10"
          aria-label="Close details"
        >
          <X size={17} />
        </button>

        <div className="max-h-[calc(100vh-24px)] overflow-y-auto p-5 sm:max-h-[calc(100vh-48px)] sm:p-7">
          <div className="flex flex-col gap-5 sm:flex-row">
            <div className="relative mx-auto w-32 shrink-0 sm:mx-0 sm:w-[132px]">
              <Cover
                src={entry.cover_image}
                alt={entry.title}
                mediaType={entry.media_type}
                size="hero"
                className="aspect-[2/3] w-full rounded-xl border-2 border-ink shadow-lift"
                iconSize={28}
              />
              <div className="absolute -left-2 -top-2 flex h-9 min-w-9 items-center justify-center rounded-lg border-2 border-ink bg-brand-500 px-2 font-display text-sm font-extrabold text-brand-fg shadow-seal">
                #{entry.rank_position ?? '–'}
              </div>
            </div>

            <div className="min-w-0 flex-1 pr-8">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className={cn('chip', mediaClass(entry.media_type))}>{mediaLabel(entry.media_type)}</span>
                {rankScope && (
                  <span
                    className={cn('chip', categoryClass(entry.category))}
                    title="This entry is ranked only inside its own category list"
                  >
                    {rankScope}
                  </span>
                )}
                <span className={cn('chip', statusClass(entry.status))}>{statusLabel(entry.status)}</span>
                {entry.season_ids?.length > 1 && (
                  <span
                    title="Episode total and progress cover every linked season and movie"
                    className="chip border border-brand-600/30 bg-brand-50 text-brand-800"
                  >
                    {groupLabel(entry.seasons, entry.season_ids.length)} grouped
                  </span>
                )}
                {headerCompleted && (
                  <span className="chip border border-emerald-700/25 bg-emerald-600/10 text-emerald-800">
                    <Check size={10} /> Completed
                  </span>
                )}
              </div>
              <h2
                id="entry-modal-title"
                className="mt-2.5 font-display text-[23px] font-extrabold leading-tight tracking-tight text-ink sm:text-[26px]"
              >
                {entry.title}
              </h2>
              <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] text-ink-600">
                <span className="font-semibold text-ink-800">{headerProgressLabel}</span>
                <span className="text-ink-300">/</span>
                <span>
                  Rank #{entry.rank_position ?? '–'} of {totalRanked}
                  {rankScope ? ` in ${rankScope}` : ''}
                </span>
                {behind > 0 && (
                  <>
                    <span className="text-ink-300">/</span>
                    <span className="font-medium text-amber-800">
                      Behind by {behind} {units.plural}
                    </span>
                  </>
                )}
              </div>
              {nextRelease && (
                <div
                  title={nextRelease.detail}
                  className={cn(
                    'mt-2.5 inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium',
                    nextRelease.tone === 'tba'
                      ? 'border-amber-700/25 bg-amber-500/15 text-amber-900'
                      : 'border-sky-700/25 bg-sky-500/10 text-sky-800',
                  )}
                >
                  <CalendarClock size={12} />
                  {nextRelease.summary}
                </div>
              )}
              {entry.genres?.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {entry.genres.slice(0, 6).map((genre) => (
                    <span
                      key={genre}
                      className="rounded-md border border-ink/15 bg-paper-100 px-2 py-1 font-mono text-[10px] text-ink-600"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-3 font-mono text-[10.5px] text-ink-500">
                {entry.last_synced_at && <span>Synced {new Date(entry.last_synced_at).toLocaleDateString()}</span>}
                {anilistUrl && (
                  <a
                    href={anilistUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-semibold text-brand-700 underline decoration-brand-500/40 underline-offset-2 transition-colors hover:text-brand-600"
                  >
                    View on AniList <ExternalLink size={11} />
                  </a>
                )}
              </div>
            </div>
          </div>

          <div className="my-6 h-px bg-ink/10" />

          {hasSeasons ? (
            <div>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-ink-500">
                    Seasons, movies &amp; specials
                  </div>
                </div>
                <span className="chip border-brand-600/35 bg-paper-100 px-2 py-0.5 text-[9.5px] text-brand-800">
                  {seasonsDraft.filter((season) => season.completed).length} / {seasonsDraft.length} watched
                </span>
              </div>

              <div className="space-y-2">
                {seasonsDraft.map((season, index) => {
                  const unlocked = index === 0 || seasonsDraft[index - 1]?.completed
                  const episodes = season.episodes
                  const kindLabel = partKindLabel(season, index, seasonsDraft)
                  const isMovie = isMoviePart(season)
                  const isSpecial = isSpecialPart(season)
                  const seasonNumber =
                    isMovie || isSpecial ? null : Number(kindLabel.replace(/\D/g, '')) || index + 1
                  const fallbackTitle = kindLabel.toLowerCase()
                  const showTitle =
                    season.title &&
                    season.title.toLowerCase() !== fallbackTitle &&
                    season.title.toLowerCase() !== `season ${index + 1}`
                  return (
                    <div
                      key={season.anilist_id ?? index}
                      className={cn(
                        'rounded-xl border-[1.5px] p-3 transition-colors',
                        !unlocked
                          ? 'border-ink/10 bg-paper-100/60'
                          : season.completed
                            ? 'border-emerald-700/25 bg-emerald-50/50'
                            : 'border-ink/25 bg-paper-50',
                      )}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={cn(
                            'flex h-6 w-6 shrink-0 items-center justify-center rounded-md border-[1.5px] font-mono text-[10px] font-bold',
                            season.completed
                              ? 'border-emerald-700/40 bg-emerald-600 text-emerald-fg'
                              : unlocked
                                ? 'border-brand-600/50 bg-brand-50 text-brand-800'
                                : 'border-ink/15 bg-paper-100 text-ink-400',
                          )}
                        >
                          {season.completed ? (
                            <Check size={13} strokeWidth={3} />
                          ) : isMovie ? (
                            'M'
                          ) : isSpecial ? (
                            <span className="text-[9px] leading-none">SP</span>
                          ) : (
                            seasonNumber
                          )}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-baseline gap-x-1.5">
                            <span
                              className={cn(
                                'font-display text-[13px] font-bold',
                                unlocked ? 'text-ink' : 'text-ink-400',
                              )}
                            >
                              {kindLabel}
                            </span>
                            {showTitle && (
                              <span
                                className={cn(
                                  'truncate text-[11px]',
                                  unlocked ? 'text-ink-500' : 'text-ink-400',
                                )}
                              >
                                {season.title}
                              </span>
                            )}
                          </div>
                          <div
                            className={cn(
                              'mt-0.5 font-mono text-[10px]',
                              unlocked ? 'text-ink-500' : 'text-ink-400',
                            )}
                          >
                            {unlocked
                              ? episodes != null && episodes > 0
                                ? `${season.progress} / ${episodes} ${episodeWord(episodes)}`
                                : `${season.progress} ${episodeWord(season.progress)} seen`
                              : episodes != null && episodes > 0
                                ? `${episodes} ${episodeWord(episodes)}`
                                : null}
                          </div>
                        </div>

                        {unlocked ? (
                          <button
                            type="button"
                            role="checkbox"
                            aria-checked={season.completed}
                            aria-label={`Seen ${kindLabel}`}
                            onClick={() => toggleSeasonCompleted(index, !season.completed)}
                            className={cn(
                              'inline-flex h-8 items-center gap-1.5 rounded-lg border-[1.5px] px-2.5 text-[11.5px] font-semibold transition-all',
                              season.completed
                                ? 'border-emerald-700/35 bg-emerald-600/10 text-emerald-800'
                                : 'border-ink/25 bg-paper-50 text-ink-700 hover:border-emerald-700/50 hover:bg-emerald-50',
                            )}
                          >
                            <span
                              className={cn(
                                'flex h-3.5 w-3.5 items-center justify-center rounded border-[1.5px]',
                                season.completed
                                  ? 'border-emerald-800 bg-emerald-600 text-emerald-fg'
                                  : 'border-ink/35 bg-paper-50',
                              )}
                            >
                              {season.completed && <Check size={10} strokeWidth={3} />}
                            </span>
                            Seen
                          </button>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-lg border border-ink/10 bg-paper-100 px-2 py-1 font-mono text-[9.5px] uppercase tracking-wider text-ink-400">
                            <Lock size={11} /> Locked
                          </span>
                        )}
                      </div>

                      {unlocked && (
                        <div className="mt-2.5 flex flex-wrap items-center gap-2 pl-8">
                          <button
                            type="button"
                            onClick={() => setSeasonProgress(index, season.progress - 1)}
                            disabled={season.progress <= 0}
                            aria-label={`Decrease ${kindLabel} episodes seen`}
                            className="icon-btn h-8 w-8"
                          >
                            <Minus size={13} />
                          </button>
                          <input
                            type="number"
                            min={0}
                            max={episodes ?? undefined}
                            value={season.progress}
                            onChange={(event) =>
                              setSeasonProgress(index, event.target.value.replace(/[^\d]/g, ''))
                            }
                            aria-label={`${kindLabel} episodes seen`}
                            className="h-8 w-16 rounded-lg border-[1.5px] border-ink/25 bg-paper-50 text-center text-[12.5px] font-bold tabular-nums text-ink transition-colors focus:border-brand-600 focus:bg-[var(--field-focus-bg)]"
                          />
                          <button
                            type="button"
                            onClick={() => setSeasonProgress(index, season.progress + 1)}
                            disabled={episodes != null && season.progress >= episodes}
                            aria-label={`Increase ${kindLabel} episodes seen`}
                            className="icon-btn h-8 w-8"
                          >
                            <Plus size={13} />
                          </button>
                          <span className="text-[11.5px] text-ink-500">
                            {episodes != null ? `of ${episodes} ${episodeWord(episodes)}` : 'episodes seen'}
                          </span>
                          {episodes != null && episodes > 0 && (
                            <span className="ml-auto hidden h-1.5 w-20 overflow-hidden rounded-full bg-paper-200 sm:block">
                              <span
                                className="block h-full rounded-full bg-brand-500 transition-all"
                                style={{ width: `${Math.round((season.progress / episodes) * 100)}%` }}
                              />
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <span className="text-[11.5px] text-ink-500">
                  {seasonsDraft.reduce((sum, season) => sum + Number(season.progress || 0), 0)}
                  {seasonsDraft.every((season) => season.episodes != null)
                    ? ` / ${seasonsDraft.reduce((sum, season) => sum + Number(season.episodes || 0), 0)} episodes`
                    : ' episodes seen'}
                </span>
                <button
                  type="button"
                  onClick={toggleCompleted}
                  role="checkbox"
                  aria-checked={completed}
                  className={cn(
                    'inline-flex h-9 items-center gap-2 rounded-xl border-[1.5px] px-3.5 text-[12px] font-semibold transition-all active:translate-x-px active:translate-y-px',
                    completed
                      ? 'border-emerald-700/35 bg-emerald-600/10 text-emerald-800'
                      : 'border-ink/25 bg-paper-50 text-ink-800 shadow-xs hover:border-emerald-700/50 hover:bg-emerald-50 hover:text-emerald-900 hover:shadow-none',
                  )}
                >
                  <span
                    className={cn(
                      'flex h-4 w-4 items-center justify-center rounded border-[1.5px] transition-colors',
                      completed
                        ? 'border-emerald-800 bg-emerald-600 text-emerald-fg'
                        : 'border-ink/35 bg-paper-50',
                    )}
                  >
                    {completed && <Check size={11} strokeWidth={3} />}
                  </span>
                  I&apos;ve seen the whole anime
                </button>
              </div>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
              <div>
                <label className="mb-2 block font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-ink-500">
                  Progress ({units.long})
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => stepProgress(-1)}
                    disabled={clampInt(progressDraft, 0, max) <= 0}
                    aria-label="Decrease progress"
                    className="icon-btn h-10 w-10"
                  >
                    <Minus size={15} />
                  </button>
                  <input
                    type="number"
                    min={0}
                    max={max}
                    value={progressDraft}
                    onChange={(event) => setProgressDraft(event.target.value.replace(/[^\d]/g, '').slice(0, 6))}
                    onBlur={normalizeDraft}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') {
                        event.preventDefault()
                        normalizeDraft()
                      }
                    }}
                    aria-label={`${units.long} completed`}
                    className="h-10 w-20 rounded-xl border-[1.5px] border-ink/25 bg-paper-50 text-center text-sm font-bold tabular-nums text-ink transition-colors focus:border-brand-600 focus:bg-[var(--field-focus-bg)]"
                  />
                  <button
                    type="button"
                    onClick={() => stepProgress(1)}
                    disabled={max != null && clampInt(progressDraft, 0, max) >= max}
                    aria-label="Increase progress"
                    className="icon-btn h-10 w-10"
                  >
                    <Plus size={15} />
                  </button>
                  {(entry.total_units != null || entry.latest_aired_unit != null || !isManga) && (
                    <span className="ml-1 text-[12.5px] text-ink-600">
                      {entry.total_units != null
                        ? `of ${entry.total_units} ${units.long}`
                        : entry.latest_aired_unit != null
                          ? `of ${entry.latest_aired_unit} released`
                          : 'of unknown total'}
                    </span>
                  )}
                </div>
              </div>

              <button
                type="button"
                onClick={toggleCompleted}
                role="checkbox"
                aria-checked={completed}
                className={cn(
                  'inline-flex h-10 items-center gap-2 rounded-xl border-[1.5px] px-3.5 text-[12.5px] font-semibold transition-all active:translate-x-px active:translate-y-px',
                  completed
                    ? 'border-emerald-700/35 bg-emerald-600/10 text-emerald-800'
                    : 'border-ink/25 bg-paper-50 text-ink-800 shadow-xs hover:border-emerald-700/50 hover:bg-emerald-50 hover:text-emerald-900 hover:shadow-none',
                )}
              >
                <span
                  className={cn(
                    'flex h-4 w-4 items-center justify-center rounded border-[1.5px] transition-colors',
                    completed ? 'border-emerald-800 bg-emerald-600 text-emerald-fg' : 'border-ink/35 bg-paper-50',
                  )}
                >
                  {completed && <Check size={11} strokeWidth={3} />}
                </span>
                Mark as completed
              </button>
            </div>
          )}

          {isManga && (
            <div className="mt-6 grid max-w-lg gap-3 sm:grid-cols-2">
              <label>
                <span className="mb-1.5 block text-[13px] font-semibold text-ink">Latest released chapter</span>
                <input
                  type="number" min={0} step={1} className="field text-[13px]"
                  placeholder="Chapter number unavailable" value={chapterDraft}
                  onChange={(event) => setChapterDraft(event.target.value.replace(/[^\d]/g, '').slice(0, 6))}
                />
              </label>
              <label>
                <span className="mb-1.5 block text-[13px] font-semibold text-ink">Set next chapter date</span>
                <input type="date" className="field text-[13px]" value={chapterDate} onChange={(event) => setChapterDate(event.target.value)} />
              </label>
              <p className="text-[11.5px] text-ink-500 sm:col-span-2">
                {entry.next_release?.provider_url && (
                  <a className="font-semibold text-brand-700 hover:underline" href={entry.next_release.provider_url} target="_blank" rel="noreferrer">
                    {entry.next_release.provider}
                  </a>
                )}
                {!nextRelease?.relativeText && !entry.next_release?.date && entry.status !== 'FINISHED' && (
                  <span className={entry.next_release?.provider_url ? 'ml-2' : undefined}>Next chapter date unannounced</span>
                )}
              </p>
            </div>
          )}

          {rankScope && (
            <label className="mt-6 block max-w-xs">
              <span className="mb-1.5 block text-[13px] font-semibold text-ink">Romance placement</span>
              <select
                className="field text-[13px]"
                value={romanceOverride}
                onChange={(event) => setRomanceOverride(event.target.value)}
              >
                <option value="">Automatic (use genre)</option>
                <option value="NON_ROMANCE">General</option>
                <option value="ROMANCE">Romance</option>
              </select>
            </label>
          )}

          <div className="mt-6 grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="liked-notes"
                className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-emerald-800"
              >
                <ThumbsUp size={12} /> What I liked
              </label>
              <textarea
                id="liked-notes"
                rows={4}
                value={liked}
                onChange={(event) => setLiked(event.target.value)}
                placeholder="Characters, art, fights, a scene that stayed with you…"
                className="field min-h-[112px] resize-y text-[13px] leading-relaxed"
              />
            </div>
            <div>
              <label
                htmlFor="disliked-notes"
                className="mb-2 flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.18em] text-rose-800"
              >
                <ThumbsDown size={12} /> What I disliked
              </label>
              <textarea
                id="disliked-notes"
                rows={4}
                value={disliked}
                onChange={(event) => setDisliked(event.target.value)}
                placeholder="Pacing issues, tropes, filler, wasted potential…"
                className="field min-h-[112px] resize-y text-[13px] leading-relaxed"
              />
            </div>
          </div>
          <p className="mt-2.5 text-[11px] leading-relaxed text-ink-500">
            Liked and disliked notes are fed to your local model when generating recommendations and answering
            questions about your taste.
          </p>

          {error && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-2.5 text-[12.5px] text-rose-950"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-700" />
              {error}
            </div>
          )}

          <div className="mt-6 flex flex-col-reverse items-stretch justify-between gap-3 border-t border-ink/10 pt-5 sm:flex-row sm:items-center">
            <button
              type="button"
              onClick={handleDelete}
              disabled={saving || deleting}
              className="btn-ghost h-10 px-3.5 text-rose-700 hover:border-rose-700 hover:bg-rose-50 hover:text-rose-800"
            >
              {deleting ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
              Remove from list
            </button>
            <div className="flex items-center justify-end gap-2">
              <button type="button" onClick={onClose} disabled={saving || deleting} className="btn-ghost h-10 px-4 text-[13px]">
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSave}
                disabled={saving || deleting || !hasChanges}
                className="btn-primary h-10 px-4 text-[13px]"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                Save changes
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
