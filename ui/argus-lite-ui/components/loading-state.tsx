'use client'

import { useEffect, useState } from 'react'
import { type EngineType, type TraceEvent } from '@/lib/api'
import { formatDuration } from '@/lib/reports'
import { cn } from '@/lib/utils'
import { CheckCircle2, RefreshCcw, Square } from 'lucide-react'

/** Node order matches the compiled graph. */
const NODES = ['planner', 'researcher', 'fact_checker', 'reviewer', 'formatter'] as const

const nodeCopy: Record<EngineType, Record<string, { label: string; detail: string }>> = {
  research: {
    planner:      { label: 'Planner Agent',      detail: 'Decomposing the query into search steps' },
    researcher:   { label: 'Researcher Agent',   detail: 'Fetching live data from the web via Tavily' },
    fact_checker: { label: 'Fact-Checker Agent', detail: 'Consolidating claims across sources' },
    reviewer:     { label: 'Reviewer Agent',     detail: 'Evaluating quality and flagging gaps' },
    formatter:    { label: 'Formatter Agent',    detail: 'Applying Markdown structure to the report' },
  },
  finance: {
    planner:      { label: 'Planner Agent',      detail: 'Identifying tickers from the request' },
    researcher:   { label: 'Researcher Agent',   detail: 'Pulling live market data via yFinance' },
    fact_checker: { label: 'Fact-Checker Agent', detail: 'Verifying figures and news accuracy' },
    reviewer:     { label: 'Reviewer Agent',     detail: 'Writing the investment thesis' },
    formatter:    { label: 'Formatter Agent',    detail: 'Applying Markdown structure to the report' },
  },
}

const skeletonWidths = [92, 74, 88, 58, 96, 70, 42, 80, 54, 36]

const accentMap = {
  research: { color: '#f59e0b', soft: 'rgba(245,158,11,0.08)', done: 'rgba(245,158,11,0.3)' },
  finance:  { color: '#8b5cf6', soft: 'rgba(139,92,246,0.08)', done: 'rgba(139,92,246,0.3)' },
}

/**
 * Reduce the SSE event log into pipeline position.
 *
 * An event arrives when a node FINISHES, so the active node is always the one
 * after the last event. A reviewer event carrying `revising` means the graph
 * looped back to the planner, so the pipeline rewinds.
 */
function derive(events: TraceEvent[], planning: boolean) {
  // During planning nothing has finished yet. Once running, the planner
  // already completed in the /plan call, so it starts out done.
  let doneIdx = planning ? -1 : 0
  let revisions = 0
  // Time spent in each node, summed across revision passes: the researcher's
  // total is the number that says where a run's minutes actually went.
  const timings: Record<string, number> = {}

  for (const event of events) {
    if (event.type !== 'node') continue
    if (event.elapsed_ms != null) {
      timings[event.node] = (timings[event.node] ?? 0) + event.elapsed_ms
    }
    if (event.node === 'reviewer' && event.revising) {
      revisions += 1
      doneIdx = -1          // back around to the planner
      continue
    }
    const idx = NODES.indexOf(event.node as (typeof NODES)[number])
    if (idx >= 0) doneIdx = idx
  }

  const lastDetail = [...events].reverse().find(
    (e): e is Extract<TraceEvent, { type: 'node' }> => e.type === 'node' && !!e.detail,
  )

  return { doneIdx, activeIdx: doneIdx + 1, revisions, lastDetail, timings }
}

export default function LoadingState({
  engine,
  events = [],
  phase = 'running',
  onCancel,
}: {
  engine:    EngineType
  events?:   TraceEvent[]
  phase?:    'planning' | 'running'
  /** Stops the run server-side; no further research steps start. */
  onCancel?: () => void
}) {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    const id = setInterval(() => setElapsed((p) => p + 1), 1000)
    return () => clearInterval(id)
  }, [])

  const a = accentMap[engine]
  const planning = phase === 'planning'
  const copy = nodeCopy[engine]
  const { doneIdx, activeIdx, revisions, lastDetail, timings } = derive(events, planning)

  const statusLine = planning
    ? 'Planner Agent: decomposing your query…'
    : lastDetail
      ? `${lastDetail.label}: ${lastDetail.detail}`
      : `${copy[NODES[Math.min(activeIdx, NODES.length - 1)]].label}: starting…`

  return (
    <div className="mt-8 space-y-4 animate-fade-in">

      {/* Status bar */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5 min-w-0">
          <span
            className="w-1.5 h-1.5 rounded-full flex-shrink-0 animate-pulse"
            style={{ background: a.color }}
          />
          <p className="font-mono text-xs truncate" style={{ color: a.color }}>
            {statusLine}
          </p>
        </div>
        <div className="flex items-center gap-3 flex-shrink-0">
          {revisions > 0 && (
            <span className="flex items-center gap-1 font-mono text-[10px] text-ae-sub">
              <RefreshCcw className="w-2.5 h-2.5" />
              revision {revisions}
            </span>
          )}
          <span className="font-mono text-[10px] text-ae-dim tabular-nums">
            {formatDuration(elapsed * 1000) ?? '0s'}
          </span>
          {onCancel && (
            <button
              onClick={onCancel}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-ae-border font-mono text-[10px] text-ae-sub hover:text-red-400 hover:border-red-900/60 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-red-500"
            >
              <Square className="w-2.5 h-2.5" /> Cancel
            </button>
          )}
        </div>
      </div>

      {/* Pipeline tracker, driven by real events */}
      <div className="rounded-2xl border border-ae-border bg-ae-card overflow-hidden">
        <div className="px-5 py-3 border-b border-ae-border flex items-center justify-between">
          <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
            Agent Pipeline
          </span>
          <span className="font-mono text-[9px] text-ae-dim">
            {Math.min(activeIdx + 1, NODES.length)}/{NODES.length}
          </span>
        </div>

        {NODES.map((node, i) => {
          const isDone   = i <= doneIdx
          const isActive = i === activeIdx
          const { label, detail } = copy[node]

          return (
            <div
              key={node}
              className={cn(
                'flex items-center gap-4 px-5 py-3.5 border-b border-ae-border last:border-0',
                'transition-all duration-500',
                isDone && 'opacity-70',
              )}
              style={isActive ? { background: a.soft } : undefined}
            >
              {/* State dot */}
              <div className="w-5 flex items-center justify-center flex-shrink-0">
                {isDone ? (
                  <CheckCircle2 className="w-3.5 h-3.5" style={{ color: a.done }} />
                ) : isActive ? (
                  <span className="relative flex h-2 w-2">
                    <span
                      className="animate-ping absolute inline-flex h-full w-full rounded-full opacity-75"
                      style={{ background: a.color }}
                    />
                    <span
                      className="relative inline-flex rounded-full h-2 w-2"
                      style={{ background: a.color }}
                    />
                  </span>
                ) : (
                  <span className="w-1.5 h-1.5 rounded-full bg-ae-border block" />
                )}
              </div>

              {/* Labels */}
              <div className="flex-1 min-w-0">
                <p
                  className="font-outfit text-xs font-semibold leading-none"
                  style={{ color: isActive ? a.color : isDone ? a.done : '#807e8c' }}
                >
                  {label}
                </p>
                <p className="text-[10px] text-ae-dim mt-1 truncate">
                  {isDone && lastDetail?.node === node ? lastDetail.detail : detail}
                </p>
              </div>

              {/* Status label: how long a finished node took, if known */}
              <div className="w-16 text-right flex-shrink-0">
                {isDone && (
                  <span className="font-mono text-[10px] tabular-nums text-ae-sub">
                    {formatDuration(timings[node]) ?? 'Done'}
                  </span>
                )}
                {isActive && (
                  <span
                    className="font-mono text-[9px] uppercase tracking-wider animate-pulse"
                    style={{ color: a.color }}
                  >
                    Running
                  </span>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {/* Skeleton preview */}
      <div className="rounded-2xl border border-ae-border bg-ae-card overflow-hidden">
        <div className="px-5 py-3 border-b border-ae-border">
          <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
            Awaiting Report
          </span>
        </div>
        <div className="p-6 space-y-2.5">
          <div className="h-5 w-48 rounded-lg shimmer-skel mb-5" />
          {skeletonWidths.map((w, i) => (
            <div
              key={i}
              className="h-2 rounded-full shimmer-skel"
              style={{ width: `${w}%`, animationDelay: `${i * 90}ms` }}
            />
          ))}
          <div className="pt-4 space-y-2.5">
            <div className="h-4 w-36 rounded-lg shimmer-skel mb-3" />
            {[82, 64, 73].map((w, i) => (
              <div
                key={i}
                className="h-2 rounded-full shimmer-skel"
                style={{ width: `${w}%`, animationDelay: `${(i + 10) * 90}ms` }}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
