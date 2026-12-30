import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Cpu,
  Download,
  Loader2,
  Pin,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react'
import { cn } from '../lib/format'

function ModelMeta({ model, loaded, active, isDefault, onSelect, disabled }) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={active}
      disabled={disabled}
      onClick={() => onSelect(model.name)}
      className={cn(
        'flex w-full items-center gap-3 rounded-xl border-[1.5px] px-2.5 py-2.5 text-left transition-colors disabled:cursor-wait disabled:opacity-60',
        active
          ? 'border-brand-600/50 bg-brand-50'
          : 'border-transparent hover:border-ink/15 hover:bg-paper-200/60',
      )}
    >
      <span
        className={cn(
          'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[1.5px]',
          active
            ? 'border-brand-700 bg-brand-500 text-paper-50 shadow-seal'
            : 'border-ink/20 bg-paper-100 text-ink-600',
        )}
      >
        <Cpu size={15} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span className={cn('truncate text-[13px] font-semibold', active ? 'text-brand-900' : 'text-ink')}>
            {model.name}
          </span>
          {isDefault && (
            <span title="Default model" className="inline-flex shrink-0 items-center text-brand-600">
              <Pin size={11} className="fill-brand-500/30" />
            </span>
          )}
        </span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] text-ink-500">
          {[model.parameter_size, model.quantization_level, model.size_gb ? `${model.size_gb} GB` : null]
            .filter(Boolean)
            .join(' · ') || 'Local Ollama model'}
        </span>
      </span>
      <span className="flex shrink-0 items-center gap-1.5">
        {loaded && (
          <span
            className="flex items-center gap-1 rounded-md border border-emerald-700/25 bg-emerald-600/10 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-emerald-800"
            title="Currently loaded in VRAM"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
            VRAM
          </span>
        )}
        {active && (
          <span className="flex h-5 w-5 items-center justify-center rounded-md bg-brand-500 text-paper-50">
            <Check size={12} strokeWidth={3} />
          </span>
        )}
      </span>
    </button>
  )
}

export default function ModelSelector({
  models,
  loaded,
  online,
  activeModel,
  defaultModel,
  onSelectModel,
  onSetDefault,
  onRefresh,
  refreshing,
  switching,
  numCtx,
  keepAlive,
  onOpenSettings,
  onManageModels,
  onStartOllama,
  startingOllama,
}) {
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)
  const triggerRef = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const onPointerDown = (event) => {
      if (containerRef.current && !containerRef.current.contains(event.target)) setOpen(false)
    }
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('touchstart', onPointerDown, { passive: true })
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('touchstart', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const activeLoaded = loaded.some((item) => item.name === activeModel)
  const activeInstalled = models.some((item) => item.name === activeModel)
  const isDefault = activeModel === defaultModel
  const contextLabel = numCtx ? `${Math.round(Number(numCtx) / 1024)}K context` : null

  const handleToggle = () => {
    const next = !open
    setOpen(next)
    if (next) onRefresh?.()
  }

  const handlePick = (name) => {
    setOpen(false)
    onSelectModel?.(name)
  }

  return (
    <div ref={containerRef} className="relative min-w-0 flex-1 sm:flex-none">
      <button
        ref={triggerRef}
        type="button"
        onClick={handleToggle}
        disabled={switching}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Model selector, current model ${activeModel}`}
        aria-busy={switching || undefined}
        className={cn(
          'flex h-10 w-full items-center gap-2 rounded-xl border-[1.5px] px-2.5 text-left transition-all disabled:cursor-wait sm:w-[236px]',
          open
            ? 'border-ink bg-paper-50 shadow-ink'
            : 'border-ink/25 bg-paper-50 shadow-[2px_2px_0_0_rgba(23,19,13,0.12)] hover:border-ink hover:bg-paper-100',
        )}
      >
        {switching ? (
          <Loader2 size={13} className="shrink-0 animate-spin text-brand-600" />
        ) : (
          <span
            className={cn(
              'h-2 w-2 shrink-0 rounded-full',
              activeLoaded ? 'bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.18)]' : 'bg-ink-300',
            )}
          />
        )}
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink">
          {activeModel || 'Select a model'}
        </span>
        {online && activeModel && !activeInstalled && (
          <span title="Not installed yet" className="shrink-0 text-amber-600">
            <AlertTriangle size={13} />
          </span>
        )}
        <ChevronDown
          size={15}
          className={cn('shrink-0 text-ink-500 transition-transform duration-150', open && 'rotate-180')}
        />
      </button>

      {open && (
        <div
          className="absolute left-0 top-full z-50 mt-2 w-[340px] max-w-[calc(100vw-24px)] origin-top-left animate-scale-in overflow-hidden rounded-2xl border-[1.5px] border-ink bg-paper-50 shadow-float sm:left-auto sm:right-0 sm:origin-top-right"
          role="listbox"
          aria-label="Installed Ollama models"
        >
          <div className="flex items-center justify-between gap-2 border-b-[1.5px] border-ink/15 bg-paper-100 px-3.5 py-3">
            <div>
              <div className="font-display text-[13px] font-bold tracking-tight text-ink">Ollama models</div>
              <div className="mt-0.5 font-mono text-[9.5px] uppercase tracking-wider text-ink-500">
                Installed locally · click to switch
              </div>
            </div>
            <button
              type="button"
              onClick={() => onRefresh?.()}
              disabled={refreshing}
              title="Refresh installed models"
              aria-label="Refresh installed models"
              className="icon-btn h-8 w-8 rounded-lg"
            >
              <RefreshCw size={13} className={cn(refreshing && 'animate-spin')} />
            </button>
          </div>

          <div className="max-h-[290px] overflow-y-auto p-1.5">
            {online === false && (
              <div className="m-1.5 rounded-xl border-[1.5px] border-dashed border-amber-700/50 bg-amber-100/70 p-3.5">
                <div className="flex items-center gap-2 font-mono text-[10.5px] font-semibold uppercase tracking-wide text-amber-900">
                  <AlertTriangle size={14} />
                  Ollama is offline
                </div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-700">
                  Anime Tracker can start the local Ollama engine for you. If it doesn&apos;t come online, run{' '}
                  <code className="rounded bg-ink px-1 py-0.5 font-mono text-[10.5px] text-paper-100">
                    ollama serve
                  </code>{' '}
                  or restart the app.
                </p>
                <button
                  type="button"
                  onClick={() => onStartOllama?.()}
                  disabled={startingOllama}
                  className="btn-primary mt-2.5 h-8 w-full text-[11.5px]"
                >
                  {startingOllama ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                  {startingOllama ? 'Starting Ollama…' : 'Start Ollama'}
                </button>
              </div>
            )}

            {online !== false && models.length === 0 && (
              <div className="m-1.5 rounded-xl border-[1.5px] border-dashed border-ink/20 bg-paper-100 p-3.5">
                <div className="font-display text-[13px] font-bold text-ink">No models installed yet</div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-ink-600">
                  Install a ready-to-use model right here — no terminal needed. Small works on most PCs, Medium
                  and Large are smarter if you have a bigger GPU.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false)
                    onManageModels?.()
                  }}
                  className="btn-primary mt-2.5 h-8 w-full text-[11.5px]"
                >
                  <Download size={12} />
                  Install a model
                </button>
              </div>
            )}

            {models.map((model) => (
              <ModelMeta
                key={model.name}
                model={model}
                loaded={loaded.some((item) => item.name === model.name)}
                active={model.name === activeModel}
                isDefault={model.name === defaultModel}
                onSelect={handlePick}
                disabled={switching}
              />
            ))}
          </div>

          <div className="border-t-[1.5px] border-ink/15 bg-paper-100 p-3">
            <div className="mb-2.5 flex items-center justify-between gap-2 px-0.5 font-mono text-[9.5px] uppercase tracking-wide text-ink-500">
              <span className="truncate">
                Pinned default: <span className="font-semibold text-ink-700">{defaultModel}</span>
              </span>
              {contextLabel && (
                <span className="shrink-0">
                  {contextLabel} · keep {keepAlive}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => {
                if (!isDefault && activeModel) {
                  onSetDefault(activeModel)
                  setOpen(false)
                }
              }}
              disabled={!activeModel || isDefault}
              className={cn(
                'flex h-9 w-full items-center justify-center gap-2 rounded-xl text-[12px] font-semibold transition-all',
                isDefault
                  ? 'cursor-default border-[1.5px] border-emerald-700/25 bg-emerald-600/10 text-emerald-800'
                  : 'btn-primary',
              )}
            >
              {isDefault ? (
                <>
                  <Check size={13} />
                  Default model
                </>
              ) : (
                <>
                  <Pin size={13} />
                  Set as Default
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                setOpen(false)
                onManageModels?.()
              }}
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg py-1 font-mono text-[10px] uppercase tracking-wide text-ink-600 transition-colors hover:bg-paper-200/70 hover:text-brand-700"
            >
              <Download size={11} />
              Install or manage models…
            </button>
            <button
              type="button"
              onClick={() => {
                setOpen(false)
                onOpenSettings?.()
              }}
              className="mt-0.5 flex w-full items-center justify-center gap-1.5 py-1 font-mono text-[10px] uppercase tracking-wide text-ink-500 transition-colors hover:text-ink"
            >
              <SlidersHorizontal size={11} />
              Engine settings &amp; context window
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
