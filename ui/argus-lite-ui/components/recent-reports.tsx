'use client'

import { type EngineResult, type EngineType } from '@/lib/api'
import { formatDate, formatDuration, type HistoryEntry } from '@/lib/reports'
import { cn } from '@/lib/utils'
import { BookOpen, ChevronRight, History } from 'lucide-react'

const accentMap = {
  research: { color: '#f59e0b', soft: 'rgba(245,158,11,0.07)', border: 'rgba(245,158,11,0.18)' },
  finance:  { color: '#8b5cf6', soft: 'rgba(139,92,246,0.07)', border: 'rgba(139,92,246,0.18)' },
}

const SHOWN = 5

function Row({
  report,
  kind,
  accent,
  onOpen,
}: {
  report: EngineResult
  kind:   'example' | 'history'
  accent: (typeof accentMap)[EngineType]
  onOpen: () => void
}) {
  const Icon = kind === 'example' ? BookOpen : History
  const meta = [
    kind === 'example' ? 'Example' : formatDate(report.created_at),
    formatDuration(report.duration_ms),
    report.sources?.length ? `${report.sources.length} sources` : null,
  ].filter(Boolean).join(' · ')

  return (
    <button
      onClick={onOpen}
      className={cn(
        'w-full flex items-center gap-3 px-4 py-2.5 text-left group',
        'border-b border-ae-border last:border-0 hover:bg-ae-card-hi transition-colors',
        'focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2',
      )}
      style={{ outlineColor: accent.color }}
    >
      <Icon className="w-3.5 h-3.5 flex-shrink-0" style={{ color: kind === 'example' ? accent.color : undefined }} />
      <span className="min-w-0 flex-1">
        <span className="block text-xs text-ae-sub group-hover:text-ae-text transition-colors truncate">
          {report.query}
        </span>
        <span className="block font-mono text-[10px] text-ae-dim mt-0.5">{meta}</span>
      </span>
      <ChevronRight className="w-3.5 h-3.5 flex-shrink-0 text-ae-dim group-hover:text-ae-sub transition-colors" />
    </button>
  )
}

/**
 * Reports you can open without running anything: an example of each engine's
 * output, and the reports this browser has produced before.
 *
 * The example is there for whoever opens the demo link cold. A real run takes
 * a minute or two on free-tier models, and most visitors will not wait that
 * long to find out what the project does.
 */
export default function RecentReports({
  engine,
  example,
  history,
  onOpen,
  onClear,
}: {
  engine:  EngineType
  example: EngineResult | null
  history: HistoryEntry[]
  onOpen:  (report: EngineResult) => void
  onClear: () => void
}) {
  const accent = accentMap[engine]
  const mine = history.filter((h) => h.engine === engine).slice(0, SHOWN)

  if (!example && mine.length === 0) return null

  return (
    <section aria-label="Reports" className="mt-8 animate-fade-in">
      <div className="flex items-center justify-between mb-2.5 px-1">
        <h2 className="font-mono text-[10px] uppercase tracking-[0.18em] text-ae-dim">
          {mine.length ? 'Reports' : 'See an example'}
        </h2>
        {mine.length > 0 && (
          <button
            onClick={onClear}
            className="font-mono text-[10px] text-ae-dim hover:text-ae-sub transition-colors"
          >
            Clear history
          </button>
        )}
      </div>

      <div className="rounded-xl border border-ae-border bg-ae-card overflow-hidden">
        {example && (
          <Row
            report={example}
            kind="example"
            accent={accent}
            onOpen={() => onOpen({ ...example, origin: 'example' })}
          />
        )}
        {mine.map((entry) => (
          <Row
            key={entry.id}
            report={entry}
            kind="history"
            accent={accent}
            onOpen={() => onOpen({ ...entry, origin: 'history' })}
          />
        ))}
      </div>

      {mine.length > 0 && (
        <p className="mt-2 px-1 font-mono text-[10px] text-ae-dim">
          Saved in this browser only.
        </p>
      )}
    </section>
  )
}
