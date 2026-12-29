import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  CalendarClock,
  Check,
  ExternalLink,
  Loader2,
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
  clampInt,
  cn,
  computeBehind,
  formatUnixDate,
  mediaClass,
  mediaLabel,
  nextAiringInfo,
  progressLabel,
  statusClass,
  statusLabel,
  UNIT_LABELS,
} from '../lib/format'
import Cover from './Cover'

export default function EntryDetailModal({ entry, totalRanked, onClose, onSaved, onDeleted, notify }) {
  const [progressDraft, setProgressDraft] = useState(String(entry.progress ?? 0))
  const [completed, setCompleted] = useState(Boolean(entry.user_completed))
  const [liked, setLiked] = useState(entry.liked_notes || '')
  const [disliked, setDisliked] = useState(entry.disliked_notes || '')
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState(null)
  const panelRef = useRef(null)

  useEffect(() => {
    setProgressDraft(String(entry.progress ?? 0))
    setCompleted(Boolean(entry.user_completed))
    setLiked(entry.liked_notes || '')
    setDisliked(entry.disliked_notes || '')
    setError(null)
  }, [entry.id, entry.progress, entry.user_completed, entry.liked_notes, entry.disliked_notes])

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
  const nextAiring = nextAiringInfo(entry)
  const behind = computeBehind(entry)
  const anilistUrl =
    entry.anilist_id != null
      ? `https://anilist.co/${entry.media_type === 'MANGA' ? 'manga' : 'anime'}/${entry.anilist_id}`
      : null
  const hasChanges =
    clampInt(progressDraft, 0, max) !== Number(entry.progress || 0) ||
    completed !== Boolean(entry.user_completed) ||
    (liked.trim() || '') !== (entry.liked_notes || '').trim() ||
    (disliked.trim() || '') !== (entry.disliked_notes || '').trim()

  const stepProgress = (delta) => {
    const next = clampInt(String(clampInt(progressDraft, 0, max) + delta), 0, max)
    setProgressDraft(String(next))
  }

  const normalizeDraft = () => {
    setProgressDraft(String(clampInt(progressDraft, 0, max)))
  }

  const toggleCompleted = () => {
    const next = !completed
    setCompleted(next)
    if (next && max != null) setProgressDraft(String(max))
  }

  const handleSave = async () => {
    if (saving || deleting) return
    setSaving(true)
    setError(null)
    const progress = clampInt(progressDraft, 0, max)
    try {
      const updated = await api.updateEntry(entry.id, {
        progress,
        user_completed: completed,
        liked_notes: liked.trim() ? liked : null,
        disliked_notes: disliked.trim() ? disliked : null,
      })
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
      className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto bg-black/70 p-3 backdrop-blur-sm sm:p-6"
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
        className="relative my-auto w-full max-w-2xl animate-scale-in rounded-3xl border border-white/[0.1] bg-[#10131b] shadow-float outline-none"
      >
        <button
          type="button"
          onClick={onClose}
          disabled={saving || deleting}
          className="absolute right-4 top-4 z-10 flex h-9 w-9 items-center justify-center rounded-xl border border-white/[0.08] bg-black/30 text-slate-300 backdrop-blur transition-colors hover:bg-white/[0.1] hover:text-white disabled:opacity-40"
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
                className="aspect-[2/3] w-full rounded-2xl border border-white/[0.08] shadow-card"
                iconSize={28}
              />
              <div className="absolute -left-2 -top-2 flex h-9 min-w-9 items-center justify-center rounded-xl border border-brand-400/30 bg-[#171326] px-2 font-display text-sm font-bold text-brand-200 shadow-lg">
                #{entry.rank_position ?? '–'}
              </div>
            </div>

            <div className="min-w-0 flex-1 pr-8">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className={cn('chip', mediaClass(entry.media_type))}>{mediaLabel(entry.media_type)}</span>
                <span className={cn('chip', statusClass(entry.status))}>{statusLabel(entry.status)}</span>
                {entry.user_completed && (
                  <span className="chip border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
                    <Check size={10} /> Completed
                  </span>
                )}
              </div>
              <h2
                id="entry-modal-title"
                className="mt-2.5 font-display text-[22px] font-semibold leading-tight tracking-tight text-white sm:text-2xl"
              >
                {entry.title}
              </h2>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-slate-400">
                <span className="font-medium text-slate-300">{progressLabel(entry)}</span>
                <span>·</span>
                <span>Rank #{entry.rank_position ?? '–'} of {totalRanked}</span>
                {behind > 0 && (
                  <>
                    <span>·</span>
                    <span className="text-amber-300">
                      Behind by {behind} {units.plural}
                    </span>
                  </>
                )}
              </div>
              {nextAiring && (
                <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-sky-400/15 bg-sky-400/[0.06] px-2 py-1 text-[11px] text-sky-200">
                  <CalendarClock size={12} />
                  {nextAiring.label}
                  <span className="text-sky-300/60">· {formatUnixDate(entry.next_airing_at)}</span>
                </div>
              )}
              {entry.genres?.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {entry.genres.slice(0, 6).map((genre) => (
                    <span
                      key={genre}
                      className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-2 py-1 text-[10.5px] text-slate-400"
                    >
                      {genre}
                    </span>
                  ))}
                </div>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
                {entry.last_synced_at && <span>Synced {new Date(entry.last_synced_at).toLocaleDateString()}</span>}
                {anilistUrl && (
                  <a
                    href={anilistUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-brand-300 transition-colors hover:text-brand-200"
                  >
                    View on AniList <ExternalLink size={11} />
                  </a>
                )}
              </div>
            </div>
          </div>

          <div className="my-6 h-px bg-white/[0.06]" />

          <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
            <div>
              <label className="mb-2 block text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                Progress ({units.long})
              </label>
              <div className="flex items-center gap-2">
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
                  className="h-10 w-20 rounded-xl border border-white/[0.09] bg-white/[0.035] text-center text-sm font-semibold tabular-nums text-white focus:border-brand-400/60"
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
                <span className="ml-1 text-[12.5px] text-slate-500">
                  of {entry.total_units != null ? `${entry.total_units} ${units.long}` : 'unknown total'}
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={toggleCompleted}
              role="checkbox"
              aria-checked={completed}
              className={cn(
                'inline-flex h-10 items-center gap-2 rounded-xl border px-3.5 text-[12.5px] font-medium transition-all',
                completed
                  ? 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200'
                  : 'border-white/[0.09] bg-white/[0.035] text-slate-300 hover:bg-white/[0.07]',
              )}
            >
              <span
                className={cn(
                  'flex h-4 w-4 items-center justify-center rounded border transition-colors',
                  completed ? 'border-emerald-400 bg-emerald-400 text-ink-950' : 'border-white/20',
                )}
              >
                {completed && <Check size={11} strokeWidth={3} />}
              </span>
              Mark as completed
            </button>
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="liked-notes"
                className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-emerald-300/80"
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
                className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-rose-300/80"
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
          <p className="mt-2 text-[11px] text-slate-600">
            Liked and disliked notes are fed to your local model when generating recommendations and answering
            questions about your taste.
          </p>

          {error && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-xl border border-rose-400/20 bg-rose-500/[0.08] px-3.5 py-2.5 text-[12.5px] text-rose-100"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-300" />
              {error}
            </div>
          )}

          <div className="mt-6 flex flex-col-reverse items-stretch justify-between gap-3 border-t border-white/[0.06] pt-5 sm:flex-row sm:items-center">
            <button
              type="button"
              onClick={handleDelete}
              disabled={saving || deleting}
              className="btn-ghost h-10 px-3.5 text-rose-300 hover:border-rose-400/30 hover:bg-rose-500/10 hover:text-rose-200"
            >
              {deleting ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
              Remove from list
            </button>
            <div className="flex items-center justify-end gap-2">
              <button type="button" onClick={onClose} disabled={saving || deleting} className="btn-ghost h-10 px-4">
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSave}
                disabled={saving || deleting || !hasChanges}
                className="btn-primary h-10 px-4"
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
