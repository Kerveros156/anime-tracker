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
    <div className="flex items-center gap-3 px-1.5">
      <div className="glow-orb flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-white shadow-glow">
        <Sparkles size={19} strokeWidth={2.2} />
      </div>
      <div className="min-w-0">
        <div className="font-display text-[15px] font-semibold tracking-tight text-white">Anime Tracker</div>
        <div className="mt-0.5 text-[9.5px] font-semibold uppercase tracking-[0.22em] text-brand-300/70">
          Local · Private AI
        </div>
      </div>
    </div>
  )
}

export function Sidebar({ tab, onNavigate, stats, onOpenSettings }) {
  return (
    <aside className="relative hidden h-full w-[244px] shrink-0 flex-col border-r border-white/[0.06] bg-[#0b0d13] lg:flex">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-64 bg-[radial-gradient(260px_180px_at_20%_0%,rgba(139,124,246,0.12),transparent_70%)]" />
      <div className="relative px-5 pb-5 pt-6">
        <Brand />
      </div>

      <div className="relative flex-1 overflow-y-auto px-4">
        <div className="mb-2.5 px-2.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-600">
          Workspace
        </div>
        <nav className="space-y-1" aria-label="Main navigation">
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
                  'group relative flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13.5px] transition-all duration-150',
                  active
                    ? 'bg-white/[0.075] font-medium text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.055)]'
                    : 'text-slate-400 hover:bg-white/[0.04] hover:text-slate-200',
                )}
              >
                {active && (
                  <span className="absolute -left-4 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-gradient-to-b from-brand-300 to-brand-500 shadow-[0_0_14px_rgba(139,124,246,0.8)]" />
                )}
                <Icon
                  size={18}
                  strokeWidth={active ? 2.1 : 1.8}
                  className={cn(
                    'shrink-0 transition-colors',
                    active ? 'text-brand-300' : 'text-slate-500 group-hover:text-slate-300',
                  )}
                />
                <span className="flex-1">{item.label}</span>
                {count != null && count > 0 && (
                  <span
                    className={cn(
                      'min-w-[22px] rounded-full px-1.5 py-0.5 text-center text-[10.5px] font-semibold tabular-nums',
                      active ? 'bg-brand-400/20 text-brand-200' : 'bg-white/[0.055] text-slate-500',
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
        <div className="rounded-2xl border border-white/[0.06] bg-white/[0.025] p-3.5">
          <div className="flex items-center gap-2 text-[12px] font-medium text-slate-300">
            <ShieldCheck size={15} className="text-emerald-400" />
            100% local &amp; private
          </div>
          <p className="mt-1.5 text-[11.5px] leading-relaxed text-slate-500">
            Your list, notes and chats live in one local SQLite file. No accounts, no API keys.
          </p>
        </div>

        <button
          type="button"
          onClick={onOpenSettings}
          className="group flex w-full items-center gap-3 rounded-xl border border-white/[0.07] bg-white/[0.03] px-3 py-2.5 text-[13px] font-medium text-slate-300 transition-all hover:border-white/[0.12] hover:bg-white/[0.06] hover:text-white"
        >
          <Settings2 size={17} className="text-slate-500 transition-colors group-hover:text-brand-300" />
          Settings &amp; Sync
        </button>
      </div>
    </aside>
  )
}

export function MobileNav({ tab, onNavigate, onOpenSettings, stats }) {
  return (
    <nav
      className="relative z-40 flex shrink-0 items-stretch justify-around border-t border-white/[0.08] bg-[#0b0d13]/95 px-1 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:hidden"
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
              active ? 'text-brand-200' : 'text-slate-500 hover:text-slate-300',
            )}
          >
            <span className="relative">
              <Icon size={19} strokeWidth={active ? 2.2 : 1.8} />
              {count > 0 && item.id === 'status' && (
                <span className="absolute -right-2.5 -top-1.5 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-brand-500 px-1 text-[9px] font-bold text-white">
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
        className="flex min-w-0 flex-1 flex-col items-center gap-1 px-1 py-2.5 text-[9.5px] font-medium text-slate-500 transition-colors hover:text-slate-300"
      >
        <Settings2 size={19} strokeWidth={1.8} />
        <span className="truncate">Settings</span>
      </button>
    </nav>
  )
}
