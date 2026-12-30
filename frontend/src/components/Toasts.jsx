import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

const STYLES = {
  success: {
    icon: CheckCircle2,
    iconClass: 'text-emerald-300',
    accent: 'border-l-emerald-400',
  },
  error: {
    icon: AlertCircle,
    iconClass: 'text-brand-300',
    accent: 'border-l-brand-400',
  },
  info: {
    icon: Info,
    iconClass: 'text-sky-300',
    accent: 'border-l-sky-400',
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
            className={`pointer-events-auto flex animate-slide-in-right items-start gap-3 rounded-xl border-[1.5px] border-l-4 ${style.accent} border-ink bg-ink px-4 py-3 text-[13px] text-paper-100 shadow-float`}
          >
            <Icon size={17} className={`mt-0.5 shrink-0 ${style.iconClass}`} />
            <p className="min-w-0 flex-1 leading-relaxed">{toast.message}</p>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              className="-mr-1 -mt-0.5 rounded-lg p-1 text-paper-300/60 transition-colors hover:bg-paper/10 hover:text-paper-50"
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
