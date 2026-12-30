import { AlertTriangle, Download, RefreshCw } from 'lucide-react'

function Command({ children }) {
  return (
    <code className="inline-flex items-center rounded-md border border-ink bg-ink px-1.5 py-0.5 font-mono text-[11px] text-paper-100">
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
        className="flex items-start gap-3 rounded-2xl border-[1.5px] border-dashed border-amber-700/50 bg-amber-100/70 px-4 py-3 text-[12.5px] leading-relaxed text-amber-950"
      >
        <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-700" />
        <div className="min-w-0 flex-1">
          <span className="font-bold">Ollama is offline.</span>{' '}
          Open the model menu to hit <span className="font-semibold">Start Ollama</span>, or launch it from the
          Start Menu (or with <Command>ollama serve</Command>). This page reconnects automatically.
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="hidden shrink-0 items-center gap-1.5 rounded-lg border-[1.5px] border-amber-800/35 bg-paper-50 px-2.5 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-amber-900 transition-colors hover:bg-amber-100 sm:inline-flex"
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
        className="flex items-start gap-3 rounded-2xl border-[1.5px] border-dashed border-amber-700/50 bg-amber-100/70 px-4 py-3 text-[12.5px] leading-relaxed text-amber-950"
      >
        <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-700" />
        <div className="min-w-0 flex-1">
          <span className="font-bold">Model “{activeModel}” isn&apos;t installed.</span> Install it in one click from
          the model manager, or pick another installed model from the dropdown above.
        </div>
        {onManageModels && (
          <button
            type="button"
            onClick={onManageModels}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border-[1.5px] border-amber-800/35 bg-paper-50 px-2.5 py-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-amber-900 transition-colors hover:bg-amber-100"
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
