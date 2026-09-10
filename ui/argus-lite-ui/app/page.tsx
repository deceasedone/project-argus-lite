'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import TopNav       from '@/components/top-nav'
import HeroSection  from '@/components/hero-section'
import QueryInput   from '@/components/query-input'
import LoadingState from '@/components/loading-state'
import PlanReview   from '@/components/plan-review'
import SourceInput  from '@/components/source-input'
import ResultCard   from '@/components/result-card'
import {
  planQuery,
  streamRun,
  type EngineType,
  type EngineResult,
  type PlanResult,
  type TraceEvent,
} from '@/lib/api'
import { AlertCircle, RefreshCcw } from 'lucide-react'

/**
 * planning  -> POST /plan is in flight (Planner agent only)
 * reviewing -> the graph is paused server-side, waiting on the user
 * running   -> POST /run is streaming the remaining agents back
 */
type Status = 'idle' | 'planning' | 'reviewing' | 'running' | 'result' | 'error'

export default function Home() {
  const [engine, setEngine] = useState<EngineType>('research')
  const [status, setStatus] = useState<Status>('idle')
  const [plan,   setPlan]   = useState<PlanResult | null>(null)
  const [events, setEvents] = useState<TraceEvent[]>([])
  const [result, setResult] = useState<EngineResult | null>(null)
  const [error,  setError]  = useState<string | null>(null)
  const [urls,        setUrls]        = useState<string[]>([])
  const [sourcesOnly, setSourcesOnly] = useState(false)

  // Lets us abort an in-flight stream on reset or unmount, rather than
  // leaving a dangling reader writing into unmounted state.
  const abortRef = useRef<AbortController | null>(null)

  const abort = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
  }, [])

  useEffect(() => abort, [abort])

  const reset = useCallback(() => {
    abort()
    setStatus('idle'); setPlan(null); setEvents([]); setResult(null); setError(null)
  }, [abort])

  const handleEngineChange = useCallback((next: EngineType) => {
    setEngine(next); reset()
  }, [reset])

  /** Step 1: ask the Planner for a plan, then stop and show it. */
  const handleSubmit = useCallback(async (query: string) => {
    setStatus('planning'); setPlan(null); setEvents([]); setResult(null); setError(null)
    try {
      const planned = await planQuery(
        engine,
        query,
        urls.map((u) => u.trim()).filter(Boolean),
        sourcesOnly,
      )
      setPlan(planned)
      setStatus('reviewing')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unexpected error.')
      setStatus('error')
    }
  }, [engine, urls, sourcesOnly])

  /** Step 2: resume the paused graph with whatever the user approved. */
  const handleApprove = useCallback(async (approved: string[]) => {
    if (!plan) return

    setStatus('running'); setEvents([])
    const controller = new AbortController()
    abortRef.current = controller

    try {
      await streamRun(
        { engine, threadId: plan.thread_id, plan: approved, sourcesOnly: plan.sources_only },
        (event) => {
          if (event.type === 'complete') {
            setResult({
              final_report: event.final_report,
              iterations:   event.iterations,
              sources:      event.sources ?? [],
            })
            setStatus('result')
          } else if (event.type === 'error') {
            setError(event.message)
            setStatus('error')
          } else {
            setEvents((prev) => [...prev, event])
          }
        },
        controller.signal,
      )
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return
      setError(err instanceof Error ? err.message : 'Unexpected error.')
      setStatus('error')
    } finally {
      abortRef.current = null
    }
  }, [engine, plan])

  const accentColor = engine === 'research' ? '#f59e0b' : '#8b5cf6'
  const busy = status === 'planning' || status === 'running'
  const showInput = status === 'idle' || status === 'planning' || status === 'error'

  return (
    <div className="min-h-screen flex flex-col bg-ae-bg">

      {/* Top Navigation */}
      <TopNav activeEngine={engine} onEngineChange={handleEngineChange} />

      {/* Dot-grid background */}
      <div className="dot-grid fixed inset-0 pointer-events-none z-0" />

      {/* Ambient blobs */}
      <div
        className="fixed top-[-120px] right-[-120px] w-[500px] h-[500px] rounded-full blur-3xl pointer-events-none z-0 transition-colors duration-1000"
        style={{ background: engine === 'research' ? 'rgba(245,158,11,0.035)' : 'rgba(139,92,246,0.035)' }}
      />
      <div
        className="fixed bottom-[-80px] left-[10%] w-[400px] h-[400px] rounded-full blur-3xl pointer-events-none z-0 transition-colors duration-1000"
        style={{ background: engine === 'research' ? 'rgba(234,88,12,0.025)' : 'rgba(109,40,217,0.025)' }}
      />

      {/* Page content */}
      <main className="relative z-10 flex-1 overflow-y-auto">
        <div className="max-w-2xl mx-auto px-6 pt-14 pb-24">

          <HeroSection engine={engine} />

          {/* Divider */}
          <div
            className="h-px w-full mb-8 rounded-full"
            style={{ background: `linear-gradient(to right, ${accentColor}30, transparent)` }}
          />

          {/* Input — hidden once a plan exists or a run is under way */}
          {showInput && (
            <>
              <QueryInput
                engine={engine}
                onSubmit={handleSubmit}
                isLoading={busy}
              />
              <SourceInput
                engine={engine}
                urls={urls}
                onChange={setUrls}
                sourcesOnly={sourcesOnly}
                onSourcesOnlyChange={setSourcesOnly}
                disabled={busy}
              />
            </>
          )}

          {/* Plan approval gate */}
          {status === 'reviewing' && plan && (
            <PlanReview
              engine={engine}
              query={plan.query}
              plan={plan.plan}
              sources={plan.sources}
              sourcesOnly={plan.sources_only}
              onApprove={handleApprove}
              onCancel={reset}
            />
          )}

          {/* Live pipeline */}
          {busy && (
            <LoadingState
              engine={engine}
              events={events}
              phase={status === 'planning' ? 'planning' : 'running'}
            />
          )}

          {/* Error */}
          {status === 'error' && error && (
            <div className="mt-6 rounded-2xl border border-red-900/40 bg-red-950/20 p-5 animate-fade-in">
              <div className="flex items-start gap-3">
                <AlertCircle className="w-4 h-4 text-red-500 flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-mono text-xs text-red-400 font-medium mb-1">Engine Error</p>
                  <p className="font-mono text-[11px] text-red-600 break-words">{error}</p>
                </div>
              </div>
              <button
                onClick={reset}
                className="mt-4 flex items-center gap-1.5 font-mono text-[11px] text-red-700 hover:text-red-400 transition-colors"
              >
                <RefreshCcw className="w-3 h-3" /> Try again
              </button>
            </div>
          )}

          {/* Result */}
          {status === 'result' && result && (
            <ResultCard result={result} engine={engine} onReset={reset} />
          )}

        </div>
      </main>
    </div>
  )
}
