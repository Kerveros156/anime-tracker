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
      <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-500/15 text-brand-200">
            <Sparkles size={15} className="animate-pulse-soft" />
          </span>
          <div className="min-w-0">
            <div className="truncate text-[13px] font-medium text-slate-100">Crafting your picks…</div>
            <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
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
                'flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-[12px] transition-colors',
                active
                  ? 'border-brand-400/25 bg-brand-500/[0.08] text-slate-100'
                  : done
                    ? 'border-white/[0.055] bg-white/[0.025] text-slate-400'
                    : 'border-white/[0.04] bg-transparent text-slate-600',
              )}
            >
              {done ? (
                <CheckCircle2 size={15} className="shrink-0 text-emerald-400" />
              ) : active ? (
                <Loader2 size={15} className="shrink-0 animate-spin text-brand-300" />
              ) : (
                <Circle size={15} className="shrink-0 text-slate-700" />
              )}
              <span className="min-w-0 flex-1 leading-snug">{stage.label}</span>
            </div>
          )
        })}
      </div>

      {log.length > 0 && (
        <div className="max-h-[120px] space-y-1.5 overflow-y-auto border-t border-white/[0.055] bg-black/15 px-4 py-3 text-[11.5px] text-slate-400 sm:px-5">
          {log.slice(-4).map((item, index) => (
            <div key={`${item.at}-${index}`} className="flex items-start gap-2">
              <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-brand-400/70" />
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
        <div key={index} className="overflow-hidden rounded-3xl border border-white/[0.055] bg-ink-850">
          <div className="shimmer h-52 w-full" />
          <div className="space-y-3 p-4">
            <div className="shimmer h-4 w-3/4 rounded-full" />
            <div className="shimmer h-3 w-full rounded-full" />
            <div className="shimmer h-3 w-5/6 rounded-full" />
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
      className="group flex animate-fade-up flex-col overflow-hidden rounded-3xl border border-white/[0.07] bg-ink-850 shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-brand-400/25 hover:shadow-glow"
      style={{ animationDelay: `${Math.min(index, 6) * 55}ms` }}
    >
      <div className="relative h-52 overflow-hidden bg-ink-800">
        <Cover
          src={rec.cover_image}
          alt={rec.title}
          mediaType={rec.media_type}
          className="h-full w-full transition-transform duration-500 group-hover:scale-[1.04]"
          iconSize={30}
        />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#0f121a] via-[#0f121a]/25 to-transparent" />
        <div className="absolute left-3 top-3 flex flex-wrap items-center gap-1.5">
          <span className={cn('chip px-2 py-1 text-[10px] backdrop-blur-md', mediaClass(rec.media_type))}>
            {mediaLabel(rec.media_type)}
          </span>
          {rec.status && (
            <span className={cn('chip px-2 py-1 text-[10px] backdrop-blur-md', statusClass(rec.status))}>
              {statusLabel(rec.status)}
            </span>
          )}
        </div>
        <div className="absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full border border-white/15 bg-black/35 font-display text-[11px] font-bold text-white backdrop-blur-md">
          {index + 1}
        </div>
        <h3 className="absolute inset-x-4 bottom-3 line-clamp-2 font-display text-[17px] font-semibold leading-snug tracking-tight text-white drop-shadow-lg">
          {rec.title}
        </h3>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-brand-300/85">
          <Wand2 size={12} />
          Why you&apos;ll like this
        </div>
        <p className="mt-2 flex-1 text-[13px] leading-relaxed text-slate-300">{rec.reason}</p>

        {rec.genres?.length > 0 && (
          <div className="mt-3.5 flex flex-wrap gap-1.5">
            {rec.genres.slice(0, 4).map((genre) => (
              <span
                key={genre}
                className="rounded-lg border border-white/[0.06] bg-white/[0.03] px-2 py-1 text-[10.5px] text-slate-400"
              >
                {genre}
              </span>
            ))}
          </div>
        )}

        <div className="mt-4 flex items-center gap-2 border-t border-white/[0.06] pt-3.5">
          {rec.added ? (
            <>
              <span className="flex h-10 flex-1 items-center justify-center gap-1.5 rounded-xl border border-emerald-400/20 bg-emerald-400/[0.08] text-[12.5px] font-medium text-emerald-300">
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
      <div className="mx-auto w-full max-w-6xl px-4 pb-28 pt-5 sm:px-6 lg:px-8 lg:pb-12 lg:pt-7">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="font-display text-[26px] font-semibold tracking-tight text-white sm:text-[30px]">
                Recommendations
              </h1>
              <span className="hidden items-center gap-1 rounded-full border border-brand-400/20 bg-brand-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-200 sm:inline-flex">
                <Compass size={10} /> Grounded by AniList
              </span>
            </div>
            <p className="mt-1 max-w-2xl text-[13px] text-slate-400">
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

        <div className="panel relative mt-4 overflow-hidden p-4 sm:p-5">
          <div className="pointer-events-none absolute -right-16 -top-24 h-56 w-56 rounded-full bg-brand-500/[0.13] blur-3xl" />
          <div className="relative">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-2 text-[13px] font-medium text-slate-100">
                  <Wand2 size={15} className="text-brand-300" />
                  Generate fresh picks
                </div>
                <div className="mt-0.5 text-[11.5px] text-slate-500">
                  Runs on <span className="font-medium text-slate-300">{model}</span> · takes about 30–60 seconds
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

            <div className="mt-3.5 flex flex-col gap-2 sm:flex-row">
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
                  className="field h-11 max-h-28 min-h-[44px] resize-none py-2.5 text-[13px] leading-relaxed disabled:opacity-60"
                />
                {mood.length > 0 && (
                  <span className="pointer-events-none absolute bottom-1.5 right-3 text-[10px] tabular-nums text-slate-600">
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
              <p className="mt-3 text-[11.5px] leading-relaxed text-slate-500">
                Tip: you don&apos;t have any ranked titles yet, so picks will lean on your mood and each title&apos;s
                genres. Add a few rankings in{' '}
                <button
                  type="button"
                  onClick={() => onNavigate?.('list')}
                  className="font-medium text-brand-300 underline decoration-brand-400/40 underline-offset-2 hover:text-brand-200"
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
            className="mt-4 flex items-start gap-2.5 rounded-2xl border border-rose-400/25 bg-rose-500/[0.085] px-4 py-3 text-[12.5px] leading-relaxed text-rose-50"
          >
            <AlertCircle size={16} className="mt-0.5 shrink-0 text-rose-300" />
            <span className="min-w-0 flex-1">{error}</span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="shrink-0 rounded-lg px-2 py-0.5 text-[11px] font-medium text-rose-200/80 hover:bg-white/[0.07]"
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
            <AlertCircle size={24} className="text-rose-300" />
            <h3 className="mt-3 text-[15px] font-medium text-white">Couldn&apos;t load saved recommendations</h3>
            <p className="mt-1.5 max-w-md text-[12.5px] text-slate-400">{loadError}</p>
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
          <div className="mt-6 rounded-3xl border border-dashed border-white/[0.1] bg-white/[0.015] px-6 py-14 text-center">
            <div className="relative mx-auto w-fit">
              <div className="glow-orb absolute inset-0 rounded-[22px] opacity-40 blur-2xl" />
              <div className="glow-orb relative flex h-16 w-16 animate-floaty items-center justify-center rounded-[22px] text-white shadow-glow">
                <Compass size={27} strokeWidth={2} />
              </div>
            </div>
            <h3 className="mt-5 font-display text-xl font-semibold text-white">No picks yet</h3>
            <p className="mx-auto mt-2 max-w-md text-[13px] leading-relaxed text-slate-400">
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
            <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-[17px] font-semibold tracking-tight text-white">
                  Picked for you
                </h2>
                <p className="mt-0.5 text-[11.5px] text-slate-500">
                  {recs.length} {recs.length === 1 ? 'title' : 'titles'} not in your list
                  {generatedAt && (
                    <span title={formatIso(generatedAt)}> · generated {relativeTime(generatedAt)}</span>
                  )}
                  {modelUsed && (
                    <>
                      {' '}
                      with <span className="text-slate-400">{modelUsed}</span>
                    </>
                  )}
                </p>
              </div>
              {generating && (
                <span className="text-[11px] text-slate-500">Regenerating will replace these when done…</span>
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
            <p className="mt-4 text-center text-[11px] text-slate-600">
              Reasons are written by your local model from your real rankings, notes and each title&apos;s AniList
              metadata. Double-check before starting something long!
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
