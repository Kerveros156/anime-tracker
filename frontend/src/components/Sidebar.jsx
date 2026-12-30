import {
  Activity,
  ListOrdered,
  MessageSquare,
  Settings2,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { cn } from '../lib/format'

export const NAV_ITEMS = [
  { id: 'chat', label: 'Home', icon: MessageSquare, title: 'Home', subtitle: 'Ask your local AI about anything anime or manga' },
  { id: 'list', label: 'My List', icon: ListOrdered, title: 'My List', subtitle: 'Your strict numbered ranking, 1 through the end', countKey: 'entries' },
  { id: 'status', label: 'Status', icon: Activity, title: 'Status', subtitle: 'Everything you are still watching or reading', countKey: 'active' },
  { id: 'recommendations', label: 'Recommendations', icon: Sparkles, title: 'Recommendations', subtitle: 'Personal picks grounded in your real rankings' },
]

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <div className="seal h-11 w-11 -rotate-2 text-[13px] tracking-tight">
        <Sparkles size={18} strokeWidth={2.2} />
      </div>
      <div className="min-w-0">
        <div className="font-display text-[18px] font-bold leading-none tracking-tight text-paper-50">
          Anime Tracker
        </div>
        <div className="mt-1.5 font-mono text-[9px] font-medium uppercase tracking-[0.2em] text-brand-300">
          Local ledger · AI
        </div>
      </div>
    </div>
  )
}

export function Sidebar({ tab, onNavigate, stats, onOpenSettings }) {
  return (
    <aside className="relative hidden h-full w-[248px] shrink-0 flex-col border-r-2 border-ink bg-night lg:flex">
      <div
        className="pointer-events-none absolute inset-0 opacity-70"
        style={{
          backgroundImage:
            'radial-gradient(circle at 1px 1px, rgba(244,239,227,0.08) 1px, transparent 0)',
          backgroundSize: '16px 16px',
        }}
      />
      <div className="relative px-5 pb-5 pt-6">
        <Brand />
      </div>

      <div className="relative flex-1 overflow-y-auto px-4">
        <div className="mb-2.5 flex items-center gap-2 px-1 font-mono text-[9.5px] font-semibold uppercase tracking-[0.22em] text-paper-300/60">
          <span>Contents</span>
          <span className="h-px flex-1 bg-paper-300/20" />
        </div>
        <nav className="space-y-1.5" aria-label="Main navigation">
          {NAV_ITEMS.map((item, index) => {
            const Icon = item.icon
            const active = tab === item.id
            const count = item.countKey ? stats?.[item.countKey] : null
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onNavigate(item.id)}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'group relative flex w-full items-center gap-2.5 rounded-xl border-[1.5px] px-3 py-2.5 text-left text-[13.5px] transition-all duration-150',
                  active
                    ? 'border-ink bg-paper-50 font-semibold text-ink shadow-[3px_3px_0_0_#cf452b]'
                    : 'border-transparent text-paper-200/75 hover:border-paper-200/15 hover:bg-paper/[0.06] hover:text-paper-50',
                )}
              >
                <span
                  className={cn(
                    'w-4 shrink-0 font-mono text-[9.5px] font-semibold tabular-nums',
                    active ? 'text-brand-600' : 'text-paper-300/40',
                  )}
                >
                  {String(index + 1).padStart(2, '0')}
                </span>
                <Icon
                  size={17}
                  strokeWidth={active ? 2.2 : 1.8}
                  className={cn(
                    'shrink-0 transition-colors',
                    active ? 'text-brand-600' : 'text-paper-300/60 group-hover:text-paper-100',
                  )}
                />
                <span className="flex-1">{item.label}</span>
                {count != null && count > 0 && (
                  <span
                    className={cn(
                      'min-w-[22px] rounded-md px-1.5 py-0.5 text-center font-mono text-[10px] font-semibold tabular-nums',
                      active ? 'bg-ink text-paper-50' : 'bg-paper/10 text-paper-200',
                    )}
                  >
                    {count}
                  </span>
                )}
              </button>
            )
          })}
        </nav>
      </div>

      <div className="relative space-y-3 p-4">
        <div className="rounded-xl border border-dashed border-paper-300/25 bg-paper/[0.035] p-3.5">
          <div className="flex items-center gap-2 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-paper-100">
            <ShieldCheck size={14} className="text-emerald-300" />
            100% local &amp; private
          </div>
          <p className="mt-2 text-[11.5px] leading-relaxed text-paper-300/70">
            Your list, notes and chats live in one local SQLite file. No accounts, no API keys.
          </p>
        </div>

        <button
          type="button"
          onClick={onOpenSettings}
          className="group flex w-full items-center gap-3 rounded-xl border-[1.5px] border-paper-200/25 bg-transparent px-3 py-2.5 text-[13px] font-medium text-paper-100 transition-all hover:border-paper-50 hover:bg-paper-50 hover:text-ink"
        >
          <Settings2 size={17} className="text-paper-300/70 transition-colors group-hover:text-brand-600" />
          Settings &amp; Sync
        </button>
      </div>
    </aside>
  )
}

export function MobileNav({ tab, onNavigate, onOpenSettings, stats }) {
  return (
    <nav
      className="relative z-40 flex shrink-0 items-stretch justify-around border-t-2 border-ink bg-night px-1 pb-[env(safe-area-inset-bottom)] lg:hidden"
      aria-label="Mobile navigation"
    >
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon
        const active = tab === item.id
        const count = item.countKey ? stats?.[item.countKey] : null
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => onNavigate(item.id)}
            aria-current={active ? 'page' : undefined}
            className={cn(
              'relative flex min-w-0 flex-1 flex-col items-center gap-1 px-1 py-2.5 text-[9.5px] font-medium transition-colors',
              active ? 'text-brand-300' : 'text-paper-300/65 hover:text-paper-100',
            )}
          >
            {active && (
              <span className="absolute inset-x-4 top-0 h-[3px] rounded-b-sm bg-brand-500" />
            )}
            <span className="relative">
              <Icon size={19} strokeWidth={active ? 2.2 : 1.8} />
              {count > 0 && item.id === 'status' && (
                <span className="absolute -right-2.5 -top-1.5 flex h-4 min-w-[16px] items-center justify-center rounded-md bg-brand-500 px-1 font-mono text-[9px] font-bold text-paper-50">
                  {count > 99 ? '99+' : count}
                </span>
              )}
            </span>
            <span className="truncate">{item.id === 'recommendations' ? 'For You' : item.label}</span>
          </button>
        )
      })}
      <button
        type="button"
        onClick={onOpenSettings}
        className="flex min-w-0 flex-1 flex-col items-center gap-1 px-1 py-2.5 text-[9.5px] font-medium text-paper-300/65 transition-colors hover:text-paper-100"
      >
        <Settings2 size={19} strokeWidth={1.8} />
        <span className="truncate">Settings</span>
      </button>
    </nav>
  )
}
