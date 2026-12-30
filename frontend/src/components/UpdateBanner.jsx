import { ArrowUpCircle, Sparkles, X } from 'lucide-react'

export default function UpdateBanner({ info, onOpen, onDismiss }) {
  if (!info?.update_available || !info?.latest_version || info.dismissed) return null
  const version = info.latest_version
  return (
    <div
      role="status"
      className="mx-3 mt-3 flex flex-wrap items-center justify-between gap-2.5 rounded-xl border-[1.5px] border-ink bg-ink px-4 py-2.5 text-[12.5px] text-paper-100 shadow-lift sm:mx-4 lg:mx-8"
    >
      <div className="flex min-w-0 items-center gap-3">
        <span className="seal h-8 w-8 -rotate-2">
          <Sparkles size={14} />
        </span>
        <span className="min-w-0">
          <span className="font-display text-[13.5px] font-bold tracking-tight text-paper-50">
            Anime Tracker v{version} is available
          </span>
          <span className="ml-2 hidden text-paper-300/80 sm:inline">
            You have v{info.current_version}. Your list, ranks and settings are kept.
          </span>
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onOpen}
          className="inline-flex items-center gap-1.5 rounded-lg border border-brand-300/40 bg-brand-500 px-3 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-paper-50 transition-colors hover:bg-brand-400"
        >
          <ArrowUpCircle size={13} />
          Update now
        </button>
        <button
          type="button"
          onClick={onOpen}
          className="rounded-lg border border-paper-200/25 bg-transparent px-2.5 py-1.5 font-mono text-[10.5px] font-medium uppercase tracking-wide text-paper-100 transition-colors hover:bg-paper/10"
        >
          What&apos;s new
        </button>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss update notification"
          title="Dismiss until the next version"
          className="ml-0.5 flex h-7 w-7 items-center justify-center rounded-lg text-paper-300/70 transition-colors hover:bg-paper/10 hover:text-paper-50"
        >
          <X size={14} />
        </button>
      </div>
    </div>
  )
}
