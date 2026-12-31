import { useState } from 'react'
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  Undo2,
  X,
} from 'lucide-react'
import { cn } from '../lib/format'

export default function TrackingBanner({
  tracking,
  onCloseSession,
  onUndo,
  onDismissError,
  busy = false,
}) {
  const [dismissedEvents, setDismissedEvents] = useState(() => new Set())
  const session = tracking?.active_session
  const browserError = tracking?.browser_error
  const undoEvent = (tracking?.events || []).find(
    (event) => event.undoable && !event.undone && !dismissedEvents.has(event.id),
  )

  if (!session && !browserError && !undoEvent) return null

  return (
    <div className="mx-3 mt-3 space-y-2 sm:mx-4 lg:mx-8">
      {browserError && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-xl border-[1.5px] border-rose-700/35 bg-rose-100/80 px-4 py-2.5 text-[12.5px] leading-relaxed text-rose-950 shadow-xs"
        >
          <span className="flex min-w-0 items-start gap-2">
            <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-700" />
            <span className="min-w-0">
              <span className="font-semibold">Managed browser closed unexpectedly.</span>{' '}
              <span className="break-words">{browserError}</span>
            </span>
          </span>
          <button
            type="button"
            onClick={onDismissError}
            className="shrink-0 rounded-lg p-1 text-rose-800 transition-colors hover:bg-rose-200/60"
            aria-label="Dismiss browser error"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {session && (
        <div className="flex flex-col gap-2.5 rounded-xl border-[1.5px] border-brand-700/35 bg-brand-50 px-4 py-2.5 text-brand-900 shadow-xs sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-start gap-2.5">
            <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-brand-700/30 bg-paper-50 text-brand-700">
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Activity size={14} />}
            </span>
            <div className="min-w-0">
              <p className="text-[12.5px] font-bold leading-snug">
                {session.media_type === 'ANIME' ? 'Watching' : 'Reading'} “{session.entry_title}”
                <span className="ml-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-brand-700">
                  {session.source_label}
                </span>
              </p>
              <p className="mt-0.5 text-[11.5px] leading-relaxed text-brand-900/85">
                {session.phase_text || 'Managed browser session active.'}
              </p>
              <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] uppercase tracking-wide text-brand-800/75">
                {session.current_label && <span>{session.current_label}</span>}
                {session.progress != null && (
                  <span>
                    Progress {session.progress}
                    {session.total_units ? `/${session.total_units}` : ''}
                  </span>
                )}
                {session.blocked_count > 0 && (
                  <span className="inline-flex items-center gap-1">
                    <ShieldCheck size={11} />
                    {session.blocked_count} blocked
                  </span>
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCloseSession}
            disabled={busy}
            className="shrink-0 self-start rounded-lg border-[1.5px] border-brand-700/35 bg-paper-50 px-2.5 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-brand-900 transition-colors hover:bg-paper-100 disabled:opacity-50 sm:self-center"
          >
            Close window
          </button>
        </div>
      )}

      {undoEvent && (
        <div className="flex flex-col gap-2.5 rounded-xl border-[1.5px] border-emerald-700/30 bg-emerald-600/10 px-4 py-2.5 text-[12.5px] text-emerald-950 shadow-xs sm:flex-row sm:items-center sm:justify-between">
          <span className="flex min-w-0 items-start gap-2">
            <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-emerald-700" />
            <span className="min-w-0 leading-relaxed">
              <span className="font-semibold">{undoEvent.entry?.entry_title || 'Progress updated'}</span>
              {undoEvent.detail ? ` — ${undoEvent.detail}` : ''}
              {undoEvent.new_progress != null && (
                <span className="ml-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-emerald-800">
                  now {undoEvent.new_progress}
                </span>
              )}
            </span>
          </span>
          <div className="flex shrink-0 items-center gap-1.5 self-start sm:self-center">
            <button
              type="button"
              onClick={() => onUndo?.(undoEvent.id)}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-lg border-[1.5px] border-emerald-700/35 bg-paper-50 px-2.5 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-emerald-900 transition-colors hover:bg-emerald-50 disabled:opacity-50"
            >
              <Undo2 size={12} />
              Undo
            </button>
            <button
              type="button"
              onClick={() =>
                setDismissedEvents((prev) => {
                  const next = new Set(prev)
                  next.add(undoEvent.id)
                  return next
                })
              }
              className={cn(
                'rounded-lg p-1.5 text-emerald-800 transition-colors hover:bg-emerald-100/70',
              )}
              aria-label="Dismiss progress notice"
            >
              <X size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
