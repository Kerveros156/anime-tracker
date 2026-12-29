import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

const STYLES = {
  success: {
    icon: CheckCircle2,
    iconClass: 'text-emerald-300',
    ring: 'border-emerald-400/20',
  },
  error: {
    icon: AlertCircle,
    iconClass: 'text-rose-300',
    ring: 'border-rose-400/25',
  },
  info: {
    icon: Info,
    iconClass: 'text-sky-300',
    ring: 'border-sky-400/20',
  },
}

export default function Toasts({ toasts, onDismiss }) {
  return (
    <div
      className="pointer-events-none fixed bottom-[78px] right-3 z-[80] flex w-[calc(100%-24px)] max-w-sm flex-col gap-2 sm:right-5 lg:bottom-5"
      aria-live="polite"
      aria-atomic="false"
    >
      {toasts.map((toast) => {
        const style = STYLES[toast.type] || STYLES.info
        const Icon = style.icon
        return (
          <div
            key={toast.id}
            role="status"
            className={`pointer-events-auto flex animate-slide-in-right items-start gap-3 rounded-2xl border ${style.ring} bg-[#12151d]/95 px-4 py-3 text-sm text-slate-200 shadow-float backdrop-blur-xl`}
          >
            <Icon size={17} className={`mt-0.5 shrink-0 ${style.iconClass}`} />
            <p className="min-w-0 flex-1 leading-relaxed">{toast.message}</p>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              className="-mr-1 -mt-0.5 rounded-lg p-1 text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-200"
              aria-label="Dismiss notification"
            >
              <X size={14} />
            </button>
          </div>
        )
      })}
    </div>
  )
}
