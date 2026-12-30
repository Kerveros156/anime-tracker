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
        'flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left transition-colors disabled:cursor-wait disabled:opacity-60',
        active ? 'bg-brand-500/[0.13]' : 'hover:bg-white/[0.05]',
      )}
    >
      <span
        className={cn(
          'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border',
          active
            ? 'border-brand-400/30 bg-brand-500/20 text-brand-200'
            : 'border-white/[0.07] bg-white/[0.035] text-slate-400',
        )}
      >
        <Cpu size={15} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span className={cn('truncate text-[13px] font-medium', active ? 'text-white' : 'text-slate-200')}>
            {model.name}
          </span>
          {isDefault && (
            <span title="Default model" className="inline-flex shrink-0 items-center text-brand-300">
              <Pin size={11} className="fill-brand-300/30" />
            </span>
          )}
        </span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10.5px] text-slate-500">
          {[model.parameter_size, model.quantization_level, model.size_gb ? `${model.size_gb} GB` : null]
            .filter(Boolean)
            .join(' · ') || 'Local Ollama model'}
        </span>
      </span>
      <span className="flex shrink-0 items-center gap-1.5">
        {loaded && (
          <span
            className="flex items-center gap-1 rounded-full border border-emerald-400/20 bg-emerald-400/10 px-1.5 py-0.5 text-[9.5px] font-medium text-emerald-300"
            title="Currently loaded in VRAM"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            VRAM
          </span>
        )}
        {active && (
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-brand-500 text-white">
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
          'flex h-10 w-full items-center gap-2 rounded-xl border px-2.5 text-left transition-all disabled:cursor-wait sm:w-[232px]',
          open
            ? 'border-brand-400/40 bg-white/[0.07]'
            : 'border-white/[0.08] bg-white/[0.035] hover:border-white/[0.15] hover:bg-white/[0.065]',
        )}
      >
        {switching ? (
          <Loader2 size={13} className="shrink-0 animate-spin text-brand-300" />
        ) : (
          <span
            className={cn(
              'h-2 w-2 shrink-0 rounded-full',
              activeLoaded ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]' : 'bg-slate-600',
            )}
          />
        )}
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-slate-100">
          {activeModel || 'Select a model'}
        </span>
        {online && activeModel && !activeInstalled && (
          <span title="Not installed yet" className="shrink-0 text-amber-300">
            <AlertTriangle size={13} />
          </span>
        )}
        <ChevronDown
          size={15}
          className={cn('shrink-0 text-slate-500 transition-transform duration-150', open && 'rotate-180')}
        />
      </button>

      {open && (
        <div
          className="absolute left-0 top-full z-50 mt-2 w-[336px] max-w-[calc(100vw-24px)] origin-top-left animate-scale-in overflow-hidden rounded-2xl border border-white/[0.1] bg-[#11141c]/[0.985] shadow-float backdrop-blur-xl sm:left-auto sm:right-0 sm:origin-top-right"
          role="listbox"
          aria-label="Installed Ollama models"
        >
          <div className="flex items-center justify-between gap-2 border-b border-white/[0.06] px-3.5 py-3">
            <div>
              <div className="text-[12px] font-semibold tracking-tight text-slate-200">Ollama models</div>
              <div className="mt-0.5 text-[10.5px] text-slate-500">Installed locally · click to switch instantly</div>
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
              <div className="m-1.5 rounded-xl border border-amber-400/15 bg-amber-400/[0.06] p-3.5">
                <div className="flex items-center gap-2 text-[12.5px] font-medium text-amber-200">
                  <AlertTriangle size={14} />
                  Ollama is offline
                </div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-slate-400">
                  Anime Tracker can start the local Ollama engine for you. If it doesn&apos;t come online, run{' '}
                  <code className="rounded bg-black/30 px-1 py-0.5 font-mono text-[10.5px] text-amber-100">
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
              <div className="m-1.5 rounded-xl border border-white/[0.07] bg-white/[0.025] p-3.5">
                <div className="text-[12.5px] font-medium text-slate-200">No models installed yet</div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-slate-400">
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

          <div className="border-t border-white/[0.06] bg-white/[0.018] p-3">
            <div className="mb-2.5 flex items-center justify-between gap-2 px-0.5 text-[10.5px] text-slate-500">
              <span className="truncate">
                Pinned default: <span className="font-medium text-slate-300">{defaultModel}</span>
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
                'flex h-9 w-full items-center justify-center gap-2 rounded-xl text-[12px] font-medium transition-all',
                isDefault
                  ? 'cursor-default border border-emerald-400/15 bg-emerald-400/[0.07] text-emerald-300'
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
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg py-1 text-[10.5px] text-slate-400 transition-colors hover:bg-white/[0.04] hover:text-brand-200"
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
              className="mt-0.5 flex w-full items-center justify-center gap-1.5 py-1 text-[10.5px] text-slate-500 transition-colors hover:text-slate-300"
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
