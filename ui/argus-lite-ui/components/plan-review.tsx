'use client'

import { useState } from 'react'
import { type EngineType, type SourceStatus } from '@/lib/api'
import { cn } from '@/lib/utils'
import { AlertTriangle, ArrowUpRight, CheckCircle2, Plus, Trash2, X } from 'lucide-react'

const accentMap = {
  research: {
    color:  '#f59e0b',
    soft:   'rgba(245,158,11,0.07)',
    border: 'rgba(245,158,11,0.18)',
    btnBg:  'linear-gradient(135deg,#f59e0b,#d97706)',
    btnFg:  '#1a0f00',
    noun:   'search queries',
    hint:   'These are the searches the Researcher agent will run. Edit or remove any before it spends a call.',
  },
  finance: {
    color:  '#8b5cf6',
    soft:   'rgba(139,92,246,0.07)',
    border: 'rgba(139,92,246,0.18)',
    btnBg:  'linear-gradient(135deg,#8b5cf6,#7c3aed)',
    btnFg:  '#f0ecff',
    noun:   'tickers',
    hint:   'These are the tickers the Researcher agent will pull market data for. Fix any it got wrong.',
  },
}

const MAX_STEPS = 12

/**
 * The human-in-the-loop gate. The graph is paused server-side after the
 * Planner node; nothing else runs until the user approves what is shown here.
 */
export default function PlanReview({
  engine,
  query,
  plan,
  sources = [],
  sourcesOnly = false,
  onApprove,
  onCancel,
}: {
  engine:       EngineType
  query:        string
  plan:         string[]
  sources?:     SourceStatus[]
  sourcesOnly?: boolean
  onApprove:    (plan: string[]) => void
  onCancel:     () => void
}) {
  const [steps, setSteps] = useState<string[]>(plan)
  const a = accentMap[engine]

  const update = (i: number, value: string) =>
    setSteps((prev) => prev.map((s, idx) => (idx === i ? value : s)))

  const remove = (i: number) =>
    setSteps((prev) => prev.filter((_, idx) => idx !== i))

  const add = () =>
    setSteps((prev) => (prev.length >= MAX_STEPS ? prev : [...prev, '']))

  const cleaned = steps.map((s) => s.trim()).filter(Boolean)
  const canRun  = cleaned.length > 0

  return (
    <div className="mt-8 space-y-4 animate-fade-up">

      {/* Header */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: a.color }} />
          <p className="font-outfit text-xs font-medium text-ae-sub truncate">
            Plan ready &mdash; awaiting your approval
          </p>
        </div>
        <button
          onClick={onCancel}
          className="flex items-center gap-1.5 font-mono text-[11px] text-ae-dim hover:text-ae-sub transition-colors flex-shrink-0"
        >
          <X className="w-3 h-3" /> Discard
        </button>
      </div>

      <div className="rounded-2xl border bg-ae-card overflow-hidden" style={{ borderColor: a.border }}>

        {/* Title bar */}
        <div className="px-5 py-3 border-b border-ae-border flex items-center justify-between gap-3">
          <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
            Proposed {a.noun}
          </span>
          <span className="font-mono text-[9px] text-ae-dim flex-shrink-0">
            {cleaned.length}/{MAX_STEPS}
          </span>
        </div>

        {/* Original query, for context */}
        <div className="px-5 py-3 border-b border-ae-border" style={{ background: a.soft }}>
          <p className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim mb-1.5">Query</p>
          <p className="text-xs text-ae-sub leading-relaxed break-words">{query}</p>
        </div>

        {/* Reference articles: outcome per URL, before anything is approved */}
        {sources.length > 0 && (
          <div className="border-b border-ae-border">
            <div className="px-5 py-2.5 flex items-center justify-between gap-3">
              <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
                Reference articles
              </span>
              <span className="font-mono text-[9px] text-ae-dim">
                {sources.filter((s) => s.ok).length}/{sources.length} usable
                {sourcesOnly && ' · web search off'}
              </span>
            </div>

            {sources.map((source) => (
              <div key={source.url} className="flex items-start gap-2.5 px-5 py-2">
                {source.ok ? (
                  <CheckCircle2 className="w-3 h-3 flex-shrink-0 mt-0.5" style={{ color: a.color }} />
                ) : (
                  <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-0.5 text-amber-600" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="font-mono text-[10px] text-ae-sub truncate">
                    {source.title || source.url}
                  </p>
                  <p className="font-mono text-[9px] text-ae-dim truncate">
                    {source.ok
                      ? `${source.chars.toLocaleString()} chars · ${source.chunks} passages`
                      : source.error || 'Could not be read'}
                  </p>
                </div>
              </div>
            ))}

            {sources.every((s) => !s.ok) && (
              <p className="px-5 pb-2.5 font-mono text-[9px] text-amber-600/80 leading-relaxed">
                None of your links could be read — research will fall back to web search.
              </p>
            )}
          </div>
        )}

        {/* Editable steps */}
        <div>
          {steps.map((step, i) => (
            <div
              key={i}
              className="flex items-center gap-3 px-5 py-2.5 border-b border-ae-border last:border-0 group"
            >
              <span
                className="font-mono text-[10px] w-5 flex-shrink-0 text-right"
                style={{ color: a.color, opacity: 0.6 }}
              >
                {i + 1}
              </span>

              <input
                value={step}
                onChange={(e) => update(i, e.target.value)}
                placeholder={engine === 'finance' ? 'TICKER' : 'Search query…'}
                className={cn(
                  'flex-1 min-w-0 bg-transparent outline-none',
                  'text-xs text-ae-text placeholder-ae-dim font-sans',
                  'border-b border-transparent focus:border-ae-border-hi transition-colors py-1',
                  engine === 'finance' && 'font-mono uppercase tracking-wider',
                )}
              />

              <button
                onClick={() => remove(i)}
                aria-label={`Remove step ${i + 1}`}
                className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-ae-dim hover:text-red-500 transition-all flex-shrink-0"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}

          {steps.length === 0 && (
            <p className="px-5 py-6 text-center font-mono text-[11px] text-ae-dim">
              No steps left. Add one, or discard and rephrase your query.
            </p>
          )}
        </div>

        {/* Footer actions */}
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-t border-ae-border">
          <button
            onClick={add}
            disabled={steps.length >= MAX_STEPS}
            className={cn(
              'flex items-center gap-1.5 font-mono text-[11px] transition-colors',
              'text-ae-dim hover:text-ae-sub',
              'disabled:opacity-30 disabled:cursor-not-allowed',
            )}
          >
            <Plus className="w-3 h-3" /> Add step
          </button>

          <button
            onClick={() => onApprove(cleaned)}
            disabled={!canRun}
            className={cn(
              'flex items-center gap-2 px-4 py-2 rounded-xl font-outfit text-xs font-semibold',
              'transition-all duration-200',
              'disabled:opacity-35 disabled:cursor-not-allowed',
              canRun && 'hover:opacity-90 hover:scale-[1.02] active:scale-[0.98]',
            )}
            style={{
              background: canRun ? a.btnBg : '#1c1c22',
              color:      canRun ? a.btnFg : '#44424e',
            }}
          >
            <ArrowUpRight className="w-3.5 h-3.5" />
            Approve &amp; Run
          </button>
        </div>
      </div>

      <p className="font-mono text-[10px] text-ae-dim leading-relaxed px-1">{a.hint}</p>
    </div>
  )
}
