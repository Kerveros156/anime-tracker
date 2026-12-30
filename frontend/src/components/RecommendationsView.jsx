import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  Circle,
  Clock3,
  Compass,
  Loader2,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
  Wand2,
} from 'lucide-react'
import { api, streamNdjson } from '../api'
import { cn, formatIso, mediaClass, mediaLabel, relativeTime, statusClass, statusLabel } from '../lib/format'
import Cover from './Cover'
import EngineBanner from './EngineBanner'

const STAGES = [
  { id: 'profile', label: 'Reading your rankings & notes' },
  { id: 'planning', label: 'Planning search angles with the model' },
  { id: 'searching', label: 'Finding real, unseen titles on AniList' },
  { id: 'shortlisting', label: 'Ranking candidates & writing reasons' },
]

const FILTERS = [
  ['ANIME', 'Anime'],
  ['MANGA', 'Manga'],
  ['BOTH', 'Both'],
]

const MODEL_STORAGE_KEY = 'anime-tracker:rec-model'

function stageIndex(stage) {
  const index = STAGES.findIndex((item) => item.id === stage)
  return index === -1 ? 0 : index
}

function GenerationProgress({ log, currentStage, elapsedSeconds, onCancel }) {
  const activeIndex = stageIndex(currentStage)
  return (
    <div className="panel mt-4 animate-fade-in overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b-[1.5px] border-ink/10 bg-paper-100 px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="seal h-8 w-8 -rotate-2">
            <Sparkles size={14} className="animate-pulse-soft" />
          </span>
          <div className="min-w-0">
            <div className="truncate font-display text-[14px] font-bold tracking-tight text-ink">Crafting your picks…</div>
            <div className="mt-0.5 flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-ink-500">
              <Clock3 size={11} />
              {elapsedSeconds}s elapsed · local model + live AniList data
            </div>
          </div>
        </div>
        <button type="button" onClick={onCancel} className="btn-ghost h-8 shrink-0 px-3 text-[11.5px]">
          <Square size={10} fill="currentColor" />
          Cancel
        </button>
      </div>

      <div className="grid gap-2 px-4 py-4 sm:grid-cols-2 sm:px-5">
        {STAGES.map((stage, index) => {
          const done = currentStage === 'done' || index < activeIndex
          const active = currentStage !== 'done' && index === activeIndex
          return (
            <div
              key={stage.id}
              className={cn(
                'flex items-center gap-2.5 rounded-xl border-[1.5px] px-3 py-2.5 text-[12px] transition-colors',
                active
                  ? 'border-brand-600/50 bg-brand-50 font-medium text-ink shadow-[2px_2px_0_0_rgba(207,69,43,0.25)]'
                  : done
                    ? 'border-emerald-700/20 bg-emerald-600/[0.06] text-ink-700'
                    : 'border-dashed border-ink/15 bg-transparent text-ink-500',
              )}
            >
              {done ? (
                <CheckCircle2 size={15} className="shrink-0 text-emerald-700" />
              ) : active ? (
                <Loader2 size={15} className="shrink-0 animate-spin text-brand-600" />
              ) : (
                <Circle size={15} className="shrink-0 text-ink-300" />
              )}
              <span className="min-w-0 flex-1 leading-snug">{stage.label}</span>
              <span className="shrink-0 font-mono text-[9.5px] tabular-nums text-ink-400">
                {String(index + 1).padStart(2, '0')}
              </span>
            </div>
          )
        })}
      </div>

      {log.length > 0 && (
        <div className="max-h-[120px] space-y-1.5 overflow-y-auto border-t-[1.5px] border-ink/10 bg-paper-100 px-4 py-3 font-mono text-[10.5px] leading-relaxed text-ink-600 sm:px-5">
          {log.slice(-4).map((item, index) => (
            <div key={`${item.at}-${index}`} className="flex items-start gap-2">
              <span className="mt-[6px] h-1.5 w-1.5 shrink-0 rounded-sm bg-brand-500" />
              <span className="min-w-0">{item.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function RecommendationSkeleton() {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {[0, 1, 2].map((index) => (
        <div key={index} className="overflow-hidden rounded-2xl border-[1.5px] border-ink/15 bg-paper-50 shadow-card">
          <div className="shimmer h-52 w-full" />
          <div className="space-y-3 p-4">
            <div className="shimmer h-4 w-3/4 rounded-md" />
            <div className="shimmer h-3 w-full rounded-md" />
            <div className="shimmer h-3 w-5/6 rounded-md" />
            <div className="shimmer h-10 w-full rounded-xl" />
          </div>
        </div>
      ))}
    </div>
  )
}

function RecommendationCard({ rec, index, adding, onAdd }) {
  return (
    <article
      className="group flex animate-fade-up flex-col overflow-hidden rounded-2xl border-[1.5px] border-ink/20 bg-paper-50 shadow-card transition-all duration-200 hover:-translate-x-0.5 hover:-translate-y-0.5 hover:border-ink hover:shadow-lift"
      style={{ animationDelay: `${Math.min(index, 6) * 55}ms` }}
    >
      <div className="relative h-52 overflow-hidden border-b-[1.5px] border-ink/15 bg-paper-200">
        <Cover
          src={rec.cover_image}
          alt={rec.title}
          mediaType={rec.media_type}
          className="h-full w-full transition-transform duration-500 group-hover:scale-[1.04]"
          iconSize={30}
        />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-night via-night/40 to-transparent" />
        <div className="absolute left-3 top-3 flex flex-wrap items-center gap-1.5">
          <span className={cn('chip px-2 py-1 text-[10px] shadow-[2px_2px_0_0_rgba(23,19,13,0.25)]', mediaClass(rec.media_type))}>
            {mediaLabel(rec.media_type)}
          </span>
          {rec.status && (
            <span className={cn('chip px-2 py-1 text-[10px] shadow-[2px_2px_0_0_rgba(23,19,13,0.25)]', statusClass(rec.status))}>
              {statusLabel(rec.status)}
            </span>
          )}
        </div>
        <div className="absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-lg border-[1.5px] border-ink bg-paper-50 font-mono text-[11px] font-bold text-ink shadow-seal">
          {index + 1}
        </div>
        <h3 className="absolute inset-x-4 bottom-3 line-clamp-2 font-display text-[18px] font-extrabold leading-snug tracking-tight text-paper-50 drop-shadow-lg">
          {rec.title}
        </h3>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-700">
          <Wand2 size={12} />
          Why you&apos;ll like this
        </div>
        <p className="mt-2 flex-1 text-[13px] leading-relaxed text-ink-700">{rec.reason}</p>

        {rec.genres?.length > 0 && (
          <div className="mt-3.5 flex flex-wrap gap-1.5">
            {rec.genres.slice(0, 4).map((genre) => (
              <span
                key={genre}
                className="rounded-md border border-ink/15 bg-paper-100 px-2 py-1 font-mono text-[10px] text-ink-600"
              >
                {genre}
              </span>
            ))}
          </div>
        )}

        <div className="mt-4 flex items-center gap-2 border-t border-ink/10 pt-3.5">
          {rec.added ? (
            <>
              <span className="flex h-10 flex-1 items-center justify-center gap-1.5 rounded-xl border-[1.5px] border-emerald-700/30 bg-emerald-600/10 text-[12.5px] font-semibold text-emerald-800">
                <Check size={14} />
                Added to your list
              </span>
              <button
                type="button"
                onClick={() => onAdd(rec, 'status')}
                className="btn-ghost h-10 shrink-0 px-3 text-[12px]"
                title="Open Status"
              >
                Status
                <ArrowRight size={13} />
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => onAdd(rec)}
              disabled={adding}
              className="btn-primary h-10 w-full text-[12.5px]"
            >
              {adding ? <Loader2 size={14} className="animate-spin" /> : <Plus size={15} />}
              {adding ? 'Adding…' : 'Add to Status'}
            </button>
          )}
        </div>
      </div>
    </article>
  )
}

export default function RecommendationsView({
  activeModel,
  settings,
  ollamaOnline,
  modelInstalled,
  refreshKey,
  hasEntries,
  onDataChanged,
  onNavigate,
  onRetryConnection,
  onManageModels,
  notify,
}) {
  const [recs, setRecs] = useState([])
  const [generatedAt, setGeneratedAt] = useState(null)
  const [modelUsed, setModelUsed] = useState(() => {
    try {
      return window.localStorage.getItem(MODEL_STORAGE_KEY) || ''
    } catch {
      return ''
    }
  })
  const [loadingCache, setLoadingCache] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [filter, setFilter] = useState('BOTH')
  const [mood, setMood] = useState('')
  const [generating, setGenerating] = useState(false)
  const [progressLog, setProgressLog] = useState([])
  const [currentStage, setCurrentStage] = useState(null)
  const [elapsedSeconds, setElapsedSeconds] = useState(0)
  const [error, setError] = useState(null)
  const [addingId, setAddingId] = useState(null)
  const [reloadToken, setReloadToken] = useState(0)

  const abortRef = useRef(null)
  const moodRef = useRef(null)
  const loadedOnceRef = useRef(false)

  const loadCache = useCallback(async (signal) => {
    try {
      const data = await api.getRecommendations(signal)
      const list = Array.isArray(data?.recommendations) ? data.recommendations : []
      setRecs(list)
      setGeneratedAt(data?.generated_at || null)
      setLoadError(null)
    } catch (err) {
      if (err?.name === 'AbortError') return
      setLoadError(err?.message || 'Could not load your saved recommendations.')
    } finally {
      if (!signal?.aborted) {
        loadedOnceRef.current = true
        setLoadingCache(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    if (!loadedOnceRef.current) setLoadingCache(true)
    loadCache(controller.signal)
    return () => controller.abort()
  }, [refreshKey, reloadToken, loadCache])

  useEffect(
    () => () => {
      abortRef.current?.abort()
    },
    [],
  )

  useEffect(() => {
    if (!generating) return undefined
    const started = Date.now()
    setElapsedSeconds(0)
    const timer = window.setInterval(() => {
      setElapsedSeconds(Math.floor((Date.now() - started) / 1000))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [generating])

  const model = activeModel || settings?.default_model || 'gemma4:12b'
  const engineReady = ollamaOnline === true && modelInstalled !== false

  const handleGenerate = async () => {
    if (generating) return
    if (!engineReady) {
      setError(
        ollamaOnline === false
          ? 'Ollama is offline. Start it from the model menu (or restart the app), then try again.'
          : `Model “${model}” isn’t installed. Install it from the model menu or pick another model above.`,
      )
      return
    }
    setError(null)
    setLoadError(null)
    setProgressLog([])
    setCurrentStage('profile')
    setGenerating(true)

    const controller = new AbortController()
    abortRef.current = controller
    let finished = false
    let cancelled = false
    let streamError = null

    try {
      await streamNdjson('/api/recommendations/stream', {
        body: { model, media_type: filter, prompt: mood.trim() || null },
        signal: controller.signal,
        onEvent: (event) => {
          if (event.type === 'progress') {
            setCurrentStage(event.stage || 'profile')
            setProgressLog((prev) => [
              ...prev,
              { stage: event.stage, message: event.message || '', at: Date.now() },
            ])
          } else if (event.type === 'done') {
            finished = true
            const list = Array.isArray(event.recommendations) ? event.recommendations : []
            setRecs(list)
            setGeneratedAt(event.generated_at || new Date().toISOString())
            setModelUsed(event.model_used || model)
            try {
              window.localStorage.setItem(MODEL_STORAGE_KEY, event.model_used || model)
            } catch {
              // storage may be unavailable in private mode
            }
            setCurrentStage('done')
            notify?.(
              list.length
                ? `Generated ${list.length} personalized ${list.length === 1 ? 'pick' : 'picks'}.`
                : 'Generation finished, but no picks came back. Try again.',
              list.length ? 'success' : 'info',
            )
            onDataChanged?.()
          } else if (event.type === 'error') {
            streamError = event.message || 'Recommendation generation failed.'
          }
        },
      })
    } catch (err) {
      if (err?.name === 'AbortError') {
        cancelled = true
      } else {
        streamError = err?.message || 'Recommendation generation failed.'
      }
    }

    if (!finished) {
      if (cancelled) {
        notify?.('Generation cancelled. Previous picks are unchanged.', 'info')
      } else {
        setError(streamError || 'Recommendation generation failed. Please try again.')
      }
    }
    if (abortRef.current === controller) abortRef.current = null
    setGenerating(false)
    setCurrentStage(null)
    setProgressLog([])
  }

  const handleAdd = async (rec, action) => {
    if (action === 'status') {
      onNavigate?.('status')
      return
    }
    if (addingId != null) return
    setAddingId(rec.anilist_id)
    try {
      const created = await api.addEntry({ anilist_id: rec.anilist_id })
      setRecs((prev) => prev.map((item) => (item.anilist_id === rec.anilist_id ? { ...item, added: true } : item)))
      notify?.(`Added “${created.title}” at rank #${created.rank_position} — it's now in your Status.`, 'success')
      onDataChanged?.()
    } catch (err) {
      if (err?.code === 'duplicate_entry') {
        setRecs((prev) => prev.map((item) => (item.anilist_id === rec.anilist_id ? { ...item, added: true } : item)))
        notify?.(err.message || 'That title is already in your list.', 'info')
      } else {
        notify?.(err?.message || 'Could not add that title to your list.', 'error')
      }
    } finally {
      setAddingId(null)
    }
  }

  const focusMood = () => {
    moodRef.current?.focus()
    moodRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-6xl px-4 pb-28 pt-6 sm:px-6 lg:px-8 lg:pb-12 lg:pt-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="eyebrow flex items-center gap-2">
              <span className="h-px w-5 bg-brand-600" />
              The reading room
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2.5">
              <h1 className="font-display text-[32px] font-extrabold leading-none tracking-tight text-ink sm:text-[38px]">
                Recommendations
              </h1>
              <span className="hidden items-center gap-1 rounded-md border-[1.5px] border-ink bg-ink px-2 py-1 font-mono text-[9.5px] font-semibold uppercase tracking-wider text-paper-50 shadow-seal sm:inline-flex">
                <Compass size={11} className="text-brand-300" /> Grounded by AniList
              </span>
            </div>
            <p className="mt-2.5 max-w-2xl text-[13px] leading-relaxed text-ink-600">
              Your local model reads your rankings and notes, searches AniList for real unseen titles, then ranks
              them and explains why each one fits you.
            </p>
          </div>
        </div>

        <div className="mt-4">
          <EngineBanner
            ollamaOnline={ollamaOnline}
            modelInstalled={modelInstalled}
            activeModel={model}
            defaultModel={settings?.default_model}
            onRetry={onRetryConnection}
            onManageModels={onManageModels}
          />
        </div>

        <div className="panel relative mt-5 overflow-hidden p-4 sm:p-5">
          <div
            className="pointer-events-none absolute inset-y-0 right-0 w-40 opacity-[0.07]"
            style={{
              backgroundImage: 'radial-gradient(circle at 1px 1px, #17130d 1.5px, transparent 0)',
              backgroundSize: '10px 10px',
            }}
          />
          <div className="relative">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex items-center gap-3">
                <span className="seal h-10 w-10 -rotate-2">
                  <Wand2 size={17} />
                </span>
                <div>
                  <div className="font-display text-[16px] font-extrabold tracking-tight text-ink">
                    Generate fresh picks
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] uppercase tracking-wider text-ink-500">
                    Runs on <span className="font-semibold text-ink-700">{model}</span> · about 30–60 seconds
                  </div>
                </div>
              </div>
              <div className="segmented" role="tablist" aria-label="Recommendation media filter">
                {FILTERS.map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    role="tab"
                    aria-selected={filter === value}
                    disabled={generating}
                    onClick={() => setFilter(value)}
                    className={cn(
                      'segmented-btn disabled:cursor-not-allowed disabled:opacity-60',
                      filter === value && 'segmented-btn-active',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-4 flex flex-col gap-2 sm:flex-row">
              <div className="relative flex-1">
                <textarea
                  ref={moodRef}
                  rows={1}
                  value={mood}
                  onChange={(event) => setMood(event.target.value.slice(0, 280))}
                  disabled={generating}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                      event.preventDefault()
                      if (!generating) handleGenerate()
                    }
                  }}
                  placeholder="Mood or request (optional) — e.g. dark thriller"
                  title="Examples: “something short, dark and psychological”, “cozy fantasy manga”, “like Frieren but darker”"
                  aria-label="Mood or request for recommendations"
                  className="field h-11 max-h-28 min-h-[44px] resize-none py-2.5 pr-14 text-[13px] leading-relaxed disabled:opacity-60"
                />
                {mood.length > 0 && (
                  <span className="pointer-events-none absolute bottom-2 right-3 font-mono text-[10px] tabular-nums text-ink-400">
                    {mood.length}/280
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={handleGenerate}
                disabled={generating || !engineReady}
                title={!engineReady ? 'Ollama must be online with an installed model' : 'Generate recommendations'}
                className="btn-primary h-11 shrink-0 px-5 text-[13px] sm:min-w-[152px]"
              >
                {generating ? (
                  <>
                    <Loader2 size={15} className="animate-spin" />
                    Generating…
                  </>
                ) : recs.length > 0 ? (
                  <>
                    <RefreshCw size={15} />
                    Regenerate
                  </>
                ) : (
                  <>
                    <Sparkles size={15} />
                    Generate
                  </>
                )}
              </button>
            </div>

            {!hasEntries && (
              <p className="mt-3 text-[11.5px] leading-relaxed text-ink-500">
                Tip: you don&apos;t have any ranked titles yet, so picks will lean on your mood and each title&apos;s
                genres. Add a few rankings in{' '}
                <button
                  type="button"
                  onClick={() => onNavigate?.('list')}
                  className="font-semibold text-brand-700 underline decoration-brand-500/40 underline-offset-2 hover:text-brand-600"
                >
                  My List
                </button>{' '}
                for sharper, more personal reasons.
              </p>
            )}
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-4 py-3 text-[12.5px] leading-relaxed text-rose-950"
          >
            <AlertCircle size={16} className="mt-0.5 shrink-0 text-rose-700" />
            <span className="min-w-0 flex-1">{error}</span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="shrink-0 rounded-lg px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-rose-800 hover:bg-rose-200/60"
            >
              Dismiss
            </button>
          </div>
        )}

        {generating && (
          <GenerationProgress
            log={progressLog}
            currentStage={currentStage}
            elapsedSeconds={elapsedSeconds}
            onCancel={() => abortRef.current?.abort()}
          />
        )}

        {loadError && recs.length === 0 && !loadingCache ? (
          <div role="alert" className="panel mt-6 flex flex-col items-center px-6 py-12 text-center">
            <AlertCircle size={24} className="text-rose-700" />
            <h3 className="mt-3 font-display text-[18px] font-extrabold text-ink">
              Couldn&apos;t load saved recommendations
            </h3>
            <p className="mt-1.5 max-w-md text-[12.5px] text-ink-600">{loadError}</p>
            <button
              type="button"
              onClick={() => {
                setLoadingCache(true)
                setReloadToken((token) => token + 1)
              }}
              className="btn-ghost mt-4 h-9 px-4 text-[12.5px]"
            >
              Try again
            </button>
          </div>
        ) : loadingCache ? (
          <div className="mt-7">
            <RecommendationSkeleton />
          </div>
        ) : recs.length === 0 ? (
          <div className="mt-6 rounded-2xl border-[1.5px] border-dashed border-ink/25 bg-paper-50/70 px-6 py-14 text-center">
            <div className="relative mx-auto w-fit">
              <div className="absolute left-1/2 top-1/2 h-20 w-20 -translate-x-1/2 -translate-y-1/2 rotate-6 rounded-[18px] border-[1.5px] border-ink/25 bg-paper-200" />
              <div className="seal relative h-16 w-16 -rotate-3 animate-floaty">
                <Compass size={27} strokeWidth={2.1} />
              </div>
            </div>
            <h3 className="mt-5 font-display text-[24px] font-extrabold tracking-tight text-ink">No picks yet</h3>
            <p className="mx-auto mt-2 max-w-md text-[13px] leading-relaxed text-ink-600">
              Choose Anime, Manga, or Both, add a mood if you like, and hit Generate. Every title comes from a live
              AniList search, filtered so nothing already in your list shows up.
            </p>
            <button
              type="button"
              onClick={focusMood}
              className="btn-soft mt-5 h-9 px-4 text-[12.5px]"
            >
              <Sparkles size={14} />
              Fine-tune your request
            </button>
          </div>
        ) : (
          <div className="mt-7">
            <div className="mb-3.5 flex flex-wrap items-end justify-between gap-2">
              <div>
                <div className="eyebrow flex items-center gap-2">
                  <span className="h-px w-4 bg-brand-600" />
                  Fresh off the press
                </div>
                <h2 className="mt-1.5 font-display text-[22px] font-extrabold tracking-tight text-ink">
                  Picked for you
                </h2>
                <p className="mt-1 font-mono text-[10.5px] uppercase tracking-wider text-ink-500">
                  {recs.length} {recs.length === 1 ? 'title' : 'titles'} not in your list
                  {generatedAt && (
                    <span title={formatIso(generatedAt)}> · generated {relativeTime(generatedAt)}</span>
                  )}
                  {modelUsed && (
                    <>
                      {' '}
                      with <span className="text-ink-700">{modelUsed}</span>
                    </>
                  )}
                </p>
              </div>
              {generating && (
                <span className="font-mono text-[10px] uppercase tracking-wider text-ink-500">
                  Regenerating will replace these when done…
                </span>
              )}
            </div>
            <div className={cn('grid gap-4 sm:grid-cols-2 xl:grid-cols-3', generating && 'opacity-55 transition-opacity')}>
              {recs.map((rec, index) => (
                <RecommendationCard
                  key={rec.anilist_id}
                  rec={rec}
                  index={index}
                  adding={addingId === rec.anilist_id}
                  onAdd={handleAdd}
                />
              ))}
            </div>
            <p className="mt-5 text-center font-mono text-[10px] uppercase tracking-wider text-ink-500">
              Reasons are written by your local model from your real rankings, notes and AniList metadata.
              Double-check before starting something long!
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
