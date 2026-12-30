import { Loader2, Power, Sparkles } from 'lucide-react'
import ModelSelector from './ModelSelector'
import { cn } from '../lib/format'

export default function TopBar({
  title,
  subtitle,
  activeModel,
  defaultModel,
  models,
  loaded,
  online,
  onSelectModel,
  onSetDefault,
  onRefreshModels,
  refreshingModels,
  switching,
  unloading,
  onUnload,
  onOpenSettings,
  onManageModels,
  onStartOllama,
  startingOllama,
  numCtx,
  keepAlive,
}) {
  const loadedModel =
    loaded.find((item) => item.name === activeModel) || (loaded.length ? loaded[0] : null)
  const vramLabel =
    online === false
      ? 'Ollama offline'
      : online === null
        ? 'Checking…'
        : loadedModel
          ? `${loadedModel.name} loaded`
          : 'Unloaded'
  const vramTitle = loadedModel
    ? `${loadedModel.name} is loaded (${loadedModel.size_vram_gb || 0} GB VRAM${
        loadedModel.expires_at ? `, keep-alive until ${new Date(loadedModel.expires_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}` : ''
      })${loaded.length > 1 ? ` · ${loaded.length} models resident` : ''}`
    : online === false
      ? 'Ollama is offline. Use Start Ollama in the model menu or restart the app.'
      : 'No model is loaded in VRAM right now.'

  const dotClass =
    online === false
      ? 'bg-slate-600'
      : loadedModel
        ? 'bg-emerald-400 shadow-[0_0_9px_rgba(52,211,153,0.85)]'
        : 'bg-slate-600'

  return (
    <header className="relative z-40 flex h-16 shrink-0 items-center justify-between gap-3 border-b border-white/[0.055] bg-ink-950/70 px-3 backdrop-blur-xl lg:h-[68px] lg:px-7">
      <div className="hidden min-w-0 xl:block">
        <h1 className="truncate font-display text-[15px] font-semibold tracking-tight text-white">{title}</h1>
        <p className="mt-0.5 max-w-[260px] truncate text-[11px] text-slate-500">{subtitle}</p>
      </div>

      <div className="flex items-center gap-2.5 xl:hidden">
        <div className="glow-orb flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-white shadow-glow">
          <Sparkles size={16} strokeWidth={2.2} />
        </div>
        <span className="hidden font-display text-[14px] font-semibold tracking-tight text-white sm:inline">
          Anime Tracker
        </span>
      </div>

      <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
        <ModelSelector
          models={models}
          loaded={loaded}
          online={online}
          activeModel={activeModel}
          defaultModel={defaultModel}
          onSelectModel={onSelectModel}
          onSetDefault={onSetDefault}
          onRefresh={onRefreshModels}
          refreshing={refreshingModels}
          switching={switching}
          numCtx={numCtx}
          keepAlive={keepAlive}
          onOpenSettings={onOpenSettings}
          onManageModels={onManageModels}
          onStartOllama={onStartOllama}
          startingOllama={startingOllama}
        />

        <div
          role="status"
          aria-live="polite"
          title={vramTitle}
          className={cn(
            'flex h-10 min-w-0 max-w-[132px] shrink-0 items-center gap-2 rounded-xl border px-2.5 text-[11.5px] font-medium sm:max-w-[220px] sm:px-3',
            loadedModel && online !== false
              ? 'border-emerald-400/15 bg-emerald-400/[0.055] text-emerald-200'
              : 'border-white/[0.08] bg-white/[0.035] text-slate-400',
          )}
        >
          <span className={cn('h-2 w-2 shrink-0 rounded-full', dotClass)} />
          <span className="truncate">{vramLabel}</span>
        </div>

        <button
          type="button"
          onClick={onUnload}
          disabled={online !== true || loaded.length === 0 || unloading}
          aria-label="Unload model from VRAM"
          title={loaded.length ? 'Unload the loaded model and free VRAM' : 'No model is currently loaded'}
          className="btn-ghost h-10 shrink-0 px-2.5 text-[12.5px] sm:px-3.5"
        >
          {unloading ? <Loader2 size={14} className="animate-spin" /> : <Power size={14} />}
          <span className="hidden sm:inline">Unload</span>
        </button>
      </div>
    </header>
  )
}
