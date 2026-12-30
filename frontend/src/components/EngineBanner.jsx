import { AlertTriangle, Download, RefreshCw } from 'lucide-react'

function Command({ children }) {
  return (
    <code className="inline-flex items-center rounded-lg border border-white/[0.09] bg-black/35 px-2 py-0.5 font-mono text-[11.5px] text-amber-100">
      {children}
    </code>
  )
}

/**
 * Friendly, actionable banner shown whenever Ollama is unreachable or the
 * selected model has not been pulled yet.
 */
export default function EngineBanner({
  ollamaOnline,
  modelInstalled,
  activeModel,
  defaultModel,
  onRetry,
  onManageModels,
}) {
  const model = activeModel || defaultModel || 'gemma4:12b'
  if (ollamaOnline === false) {
    return (
      <div
        role="alert"
        className="flex items-start gap-3 rounded-2xl border border-amber-400/20 bg-amber-400/[0.055] px-4 py-3 text-[12.5px] leading-relaxed text-amber-50/90"
      >
        <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-300" />
        <div className="min-w-0 flex-1">
          <span className="font-semibold text-amber-100">Ollama is offline.</span>{' '}
          Open the model menu to hit <span className="font-medium text-amber-100">Start Ollama</span>, or launch it
          from the Start Menu (or with <Command>ollama serve</Command>). This page reconnects automatically.
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="hidden shrink-0 items-center gap-1.5 rounded-lg border border-amber-300/20 bg-amber-300/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-100 transition-colors hover:bg-amber-300/20 sm:inline-flex"
          >
            <RefreshCw size={12} />
            Retry
          </button>
        )}
      </div>
    )
  }

  if (ollamaOnline === true && activeModel && modelInstalled === false) {
    return (
      <div
        role="alert"
        className="flex items-start gap-3 rounded-2xl border border-amber-400/20 bg-amber-400/[0.055] px-4 py-3 text-[12.5px] leading-relaxed text-amber-50/90"
      >
        <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-300" />
        <div className="min-w-0 flex-1">
          <span className="font-semibold text-amber-100">Model “{activeModel}” isn&apos;t installed.</span> Install it
          in one click from the model manager, or pick another installed model from the dropdown above.
        </div>
        {onManageModels && (
          <button
            type="button"
            onClick={onManageModels}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-amber-300/20 bg-amber-300/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-100 transition-colors hover:bg-amber-300/20"
          >
            <Download size={12} />
            Install models
          </button>
        )}
      </div>
    )
  }

  return null
}
