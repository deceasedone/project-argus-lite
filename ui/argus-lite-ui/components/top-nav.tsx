'use client'

import { type EngineType, type Health } from '@/lib/api'
import { type ApiStatus } from '@/lib/use-api-status'
import { cn } from '@/lib/utils'
import { Activity, Globe, TrendingUp } from 'lucide-react'

interface TopNavProps {
  activeEngine:   EngineType
  onEngineChange: (e: EngineType) => void
  apiStatus:      ApiStatus
  health:         Health | null
}

const engines: { id: EngineType; full: string; short: string; icon: typeof Globe; accent: string; fg: string }[] = [
  { id: 'research', full: 'Research Engine',   short: 'Research', icon: Globe,      accent: '#f59e0b', fg: '#1a0f00' },
  { id: 'finance',  full: 'Financial Analyst', short: 'Finance',  icon: TrendingUp, accent: '#8b5cf6', fg: '#1a1033' },
]

const statusCopy: Record<ApiStatus, { label: string; color: string; pulse: boolean }> = {
  checking: { label: 'Connecting',  color: '#807e8c', pulse: true  },
  waking:   { label: 'Starting up', color: '#f59e0b', pulse: true  },
  online:   { label: 'API online',  color: '#34d399', pulse: false },
  degraded: { label: 'Degraded',    color: '#f59e0b', pulse: false },
  offline:  { label: 'API offline', color: '#ef4444', pulse: false },
}

export default function TopNav({ activeEngine, onEngineChange, apiStatus, health }: TopNavProps) {
  const status = statusCopy[apiStatus]
  const models = health?.provider_chain.length ?? 0
  const tooltip = apiStatus === 'online' && health
    ? `Models: ${Object.values(health.active_models).join(', ')}`
    : status.label

  return (
    <header className="relative z-20 border-b border-ae-border bg-ae-surface/80 backdrop-blur-xl flex-shrink-0">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3 sm:gap-6">

        {/* Logo */}
        <div className="flex items-center gap-2.5 flex-shrink-0">
          <div
            className="w-6 h-6 rounded-md flex items-center justify-center flex-shrink-0"
            style={{ background: 'linear-gradient(135deg,#f59e0b,#d97706)' }}
          >
            <Activity className="w-3.5 h-3.5 text-ae-bg" />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="font-outfit text-sm tracking-tight text-ae-text" style={{ fontWeight: 700 }}>
              Argus
            </span>
            <span className="hidden sm:inline font-mono text-[9px] text-ae-dim tracking-widest uppercase">
              Lite
            </span>
          </div>
        </div>

        {/* Engine tabs */}
        <nav aria-label="Engine" className="flex items-center gap-1 p-1 rounded-xl bg-ae-card border border-ae-border flex-shrink-0">
          {engines.map((eng) => {
            const isActive = activeEngine === eng.id
            const Icon = eng.icon
            return (
              <button
                key={eng.id}
                onClick={() => onEngineChange(eng.id)}
                aria-pressed={isActive}
                className={cn(
                  'flex items-center gap-2 px-3 md:px-4 py-2 rounded-lg text-xs font-medium whitespace-nowrap',
                  'transition-all duration-200 font-outfit',
                  'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2',
                  isActive ? 'shadow-sm' : 'text-ae-sub hover:text-ae-text hover:bg-ae-card-hi',
                )}
                style={isActive ? { background: eng.accent, color: eng.fg, outlineColor: eng.accent } : { outlineColor: eng.accent }}
              >
                <Icon className="w-3.5 h-3.5 flex-shrink-0" />
                <span className="md:hidden">{eng.short}</span>
                <span className="hidden md:inline">{eng.full}</span>
              </button>
            )
          })}
        </nav>

        {/* API status: a sleeping free-tier instance otherwise looks broken */}
        <div
          className="flex items-center gap-2 flex-shrink-0"
          title={tooltip}
          role="status"
          aria-live="polite"
        >
          <span className="relative flex h-2 w-2">
            {status.pulse && (
              <span
                className="animate-ping absolute inline-flex h-full w-full rounded-full opacity-60"
                style={{ background: status.color }}
              />
            )}
            <span className="relative inline-flex rounded-full h-2 w-2" style={{ background: status.color }} />
          </span>
          <span className="hidden sm:inline font-mono text-[10px] text-ae-dim">
            {status.label}
            {apiStatus === 'online' && models > 0 && ` · ${models} model${models !== 1 ? 's' : ''}`}
          </span>
        </div>
      </div>
    </header>
  )
}
