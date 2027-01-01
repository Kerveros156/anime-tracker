import { BookOpen, Eye, Loader2, MonitorPlay, ShieldCheck, Trash2 } from 'lucide-react'

const POINTS = [
  {
    icon: MonitorPlay,
    title: 'A real browser window, controlled by Anime Tracker',
    body: 'Click Watch or Read on an active title and a managed window opens at your next episode or chapter (or the site search once, so you can pick the series). The site’s real player and reader run there.',
  },
  {
    icon: ShieldCheck,
    title: 'Ad and tracker blocking built in',
    body: 'EasyList and EasyPrivacy domain filters are downloaded only after you turn this on. Player and reader requests are excluded so playback keeps working.',
  },
  {
    icon: BookOpen,
    title: 'Progress saves automatically — and stays fixable',
    body: 'Anime saves when you reach about 90% or move to the next episode; manga saves when you reach the end of a chapter. Every automatic update can be undone from the app. Press F11 or use the corner button for fullscreen.',
  },
  {
    icon: Trash2,
    title: 'Completely optional',
    body: 'Declining keeps the feature off and downloads nothing. You can enable it later in Settings. Removing it deletes the managed browser profile, filter cache, saved site links and tracking history — your list, ranks and progress stay.',
  },
]

export default function TrackingPrompt({
  open,
  busy = null,
  browserAvailable = true,
  onEnable,
  onDecline,
}) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-[85] flex items-end justify-center overflow-y-auto bg-ink-950/70 p-0 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="tracking-prompt-title"
        className="relative my-0 w-full max-w-xl animate-fade-up rounded-t-2xl border-2 border-ink bg-paper-50 shadow-float sm:my-auto sm:rounded-2xl"
      >
        <div className="border-b-[1.5px] border-ink/10 px-5 py-4 sm:px-6">
          <div className="flex items-start gap-3">
            <span className="seal h-10 w-10 -rotate-2">
              <Eye size={17} />
            </span>
            <div className="min-w-0">
              <h2
                id="tracking-prompt-title"
                className="font-display text-[19px] font-extrabold tracking-tight text-ink"
              >
                Track what you watch and read automatically?
              </h2>
              <p className="mt-1 text-[12px] leading-relaxed text-ink-600">
                Watch/Read tracking is an optional add-on. It is off unless you turn it on now.
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-3 px-5 py-4 sm:px-6">
          <div className="grid gap-2.5 sm:grid-cols-2">
            {POINTS.map(({ icon: Icon, title, body }) => (
              <div
                key={title}
                className="rounded-xl border-[1.5px] border-ink/15 bg-paper-50 p-3 shadow-xs"
              >
                <div className="flex items-center gap-2">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-ink/15 bg-brand-50 text-brand-700">
                    <Icon size={14} />
                  </span>
                  <h3 className="text-[12px] font-bold leading-snug text-ink">{title}</h3>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-ink-600">{body}</p>
              </div>
            ))}
          </div>

          {!browserAvailable && (
            <p className="rounded-xl border-[1.5px] border-amber-700/35 bg-amber-100/70 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-amber-950">
              This build cannot find Microsoft Edge WebView2 or the optional pywebview component, so tracking
              can’t be turned on here. You can still choose “Not now”.
            </p>
          )}
        </div>

        <div className="flex flex-col-reverse gap-2 border-t-[1.5px] border-ink/10 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <button
            type="button"
            onClick={onDecline}
            disabled={Boolean(busy)}
            className="btn-ghost h-10 px-4 text-[12.5px]"
          >
            {busy === 'decline' ? <Loader2 size={14} className="animate-spin" /> : null}
            Not now
          </button>
          <button
            type="button"
            onClick={onEnable}
            disabled={Boolean(busy)}
            className="btn-primary h-10 px-4 text-[12.5px]"
          >
            {busy === 'enable' ? <Loader2 size={14} className="animate-spin" /> : <Eye size={14} />}
            Enable watch/read tracking
          </button>
        </div>
      </div>
    </div>
  )
}
