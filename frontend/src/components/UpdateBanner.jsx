import { ArrowUpCircle, Sparkles, X } from 'lucide-react'

export default function UpdateBanner({ info, onOpen, onDismiss }) {
  if (!info?.update_available || !info?.latest_version || info.dismissed) return null
  const version = info.latest_version
  return (
    <div
      role="status"
      className="mx-3 mt-3 flex flex-wrap items-center justify-between gap-2.5 rounded-2xl border border-brand-400/30 bg-gradient-to-r from-brand-500/[0.16] via-brand-500/[0.08] to-fuchsia-500/[0.08] px-4 py-2.5 text-[12.5px] text-slate-100 shadow-[0_0_30px_-12px_rgba(139,124,246,0.65)] sm:mx-4 lg:mx-8"
    >
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-brand-300/30 bg-brand-500/20 text-brand-100">
          <Sparkles size={14} />
        </span>
        <span className="min-w-0">
          <span className="font-semibold text-white">Anime Tracker v{version} is available</span>
          <span className="ml-2 hidden text-slate-400 sm:inline">
            You have v{info.current_version}. Your list, ranks and settings are kept.
          </span>
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onOpen}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-3 py-1.5 text-[11.5px] font-semibold text-white shadow-glow transition-colors hover:bg-brand-400"
        >
          <ArrowUpCircle size={13} />
          Update now
        </button>
        <button
          type="button"
          onClick={onOpen}
          className="rounded-lg border border-white/[0.1] bg-white/[0.04] px-2.5 py-1.5 text-[11.5px] font-medium text-slate-200 transition-colors hover:bg-white/[0.08]"
        >
          What&apos;s new
        </button>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss update notification"
          title="Dismiss until the next version"
          className="ml-0.5 flex h-7 w-7 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-white/[0.08] hover:text-slate-100"
        >
          <X size={14} />
        </button>
      </div>
    </div>
  )
}
