'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import TopNav        from '@/components/top-nav'
import HeroSection   from '@/components/hero-section'
import ApiBanner     from '@/components/api-banner'
import QueryInput    from '@/components/query-input'
import SourceInput   from '@/components/source-input'
import RecentReports from '@/components/recent-reports'
import PlanReview    from '@/components/plan-review'
import LoadingState  from '@/components/loading-state'
import ResultCard    from '@/components/result-card'
import {
  cancelRun,
  planQuery,
  streamRun,
  type EngineResult,
  type EngineType,
  type PlanResult,
  type TraceEvent,
} from '@/lib/api'
import { clearHistory, loadHistory, saveToHistory, type HistoryEntry } from '@/lib/reports'
import { useApiStatus } from '@/lib/use-api-status'
import examples from '@/lib/example-reports.json'
import { AlertCircle, RefreshCcw } from 'lucide-react'

const EXAMPLES = examples as Partial<Record<EngineType, EngineResult>>
const REPO_URL = 'https://github.com/deceasedone/project-argus-lite'

/**
 * idle      -> nothing in flight
 * planning  -> POST /plan is in flight (Planner agent only)
 * reviewing -> the graph is paused server-side, waiting on the user
 * running   -> POST /run is streaming the remaining agents back
 */
type Status = 'idle' | 'planning' | 'reviewing' | 'running' | 'result' | 'error'

export default function Home() {
  const [engine, setEngine] = useState<EngineType>('research')
  const [status, setStatus] = useState<Status>('idle')
  // The question lives here, not in the input, so it survives errors,
  // cancels and "New query" instead of having to be retyped.
  const [query,  setQuery]  = useState('')
  const [plan,   setPlan]   = useState<PlanResult | null>(null)
  const [events, setEvents] = useState<TraceEvent[]>([])
  const [result, setResult] = useState<EngineResult | null>(null)
  const [error,  setError]  = useState<string | null>(null)
  const [urls,        setUrls]        = useState<string[]>([])
  const [sourcesOnly, setSourcesOnly] = useState(false)
  const [history,     setHistory]     = useState<HistoryEntry[]>([])

  const api = useApiStatus()

  const abortRef  = useRef<AbortController | null>(null)
  const resultRef = useRef<HTMLDivElement>(null)
  // The server-side session that is live right now, if any: a plan awaiting
  // approval or a run in progress. Released whenever the user walks away.
  const liveThread = useRef<string | null>(null)

  // localStorage only exists in the browser, so read it after mount.
  useEffect(() => { setHistory(loadHistory()) }, [])

  // A stored report opens below the hero, out of view; bring it up. (A fresh
  // run's result replaces the live trace the user is already looking at.)
  useEffect(() => {
    if (status !== 'result' || !result?.origin) return
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    resultRef.current?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  }, [status, result])

  /** Tell the server to stop work and free what the session holds. */
  const releaseLive = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    if (liveThread.current) {
      cancelRun(liveThread.current)
      liveThread.current = null
    }
  }, [])

  // Closing the tab mid-run or with a plan pending would otherwise leave the
  // server researching, or holding the plan, for nobody.
  useEffect(() => {
    window.addEventListener('pagehide', releaseLive)
    return () => {
      window.removeEventListener('pagehide', releaseLive)
      releaseLive()
    }
  }, [releaseLive])

  const reset = useCallback(() => {
    releaseLive()
    setStatus('idle'); setPlan(null); setEvents([]); setResult(null); setError(null)
  }, [releaseLive])

  const handleEngineChange = useCallback((next: EngineType) => {
    setEngine(next); reset()
  }, [reset])

  /** Step 1: ask the Planner for a plan, then stop and show it. */
  const handleSubmit = useCallback(async (text: string) => {
    setStatus('planning'); setPlan(null); setEvents([]); setResult(null); setError(null)
    try {
      const planned = await planQuery(
        engine,
        text,
        urls.map((u) => u.trim()).filter(Boolean),
        sourcesOnly,
      )
      liveThread.current = planned.thread_id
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
        { engine, threadId: plan.thread_id, plan: approved },
        (event) => {
          if (event.type === 'complete') {
            liveThread.current = null   // finished: the server released it
            const finished: EngineResult = {
              final_report: event.final_report,
              iterations:   event.iterations,
              sources:      event.sources ?? [],
              duration_ms:  (plan.planning_ms ?? 0) + (event.duration_ms ?? 0),
              query:        plan.query,
              engine,
              created_at:   new Date().toISOString(),
            }
            setResult(finished)
            setHistory(saveToHistory({ ...finished, query: plan.query, engine, created_at: finished.created_at! }))
            setStatus('result')
          } else if (event.type === 'error') {
            liveThread.current = null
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

  /** Open a report that needs no run: an example, or one from history. */
  const openReport = useCallback((report: EngineResult) => {
    releaseLive()
    setPlan(null); setEvents([]); setError(null)
    setResult(report)
    setStatus('result')
  }, [releaseLive])

  const handleClearHistory = useCallback(() => {
    clearHistory()
    setHistory([])
  }, [])

  const accentColor = engine === 'research' ? '#f59e0b' : '#8b5cf6'
  const busy      = status === 'planning' || status === 'running'
  const showInput = status === 'idle' || status === 'planning' || status === 'error'

  return (
    <div className="min-h-screen flex flex-col bg-ae-bg">

      <TopNav
        activeEngine={engine}
        onEngineChange={handleEngineChange}
        apiStatus={api.status}
        health={api.health}
      />

      <div className="dot-grid fixed inset-0 pointer-events-none z-0" />
      <div
        className="fixed top-[-120px] right-[-120px] w-[500px] h-[500px] rounded-full blur-3xl pointer-events-none z-0 transition-colors duration-1000"
        style={{ background: engine === 'research' ? 'rgba(245,158,11,0.035)' : 'rgba(139,92,246,0.035)' }}
      />
      <div
        className="fixed bottom-[-80px] left-[10%] w-[400px] h-[400px] rounded-full blur-3xl pointer-events-none z-0 transition-colors duration-1000"
        style={{ background: engine === 'research' ? 'rgba(234,88,12,0.025)' : 'rgba(109,40,217,0.025)' }}
      />

      <main className="relative z-10 flex-1">
        <div className="max-w-2xl mx-auto px-4 sm:px-6 pt-10 sm:pt-14 pb-16">

          <HeroSection engine={engine} />

          <div
            className="h-px w-full mb-8 rounded-full"
            style={{ background: `linear-gradient(to right, ${accentColor}30, transparent)` }}
          />

          {showInput && <ApiBanner status={api.status} onRetry={api.retry} />}

          {showInput && (
            <>
              <QueryInput
                engine={engine}
                value={query}
                onChange={setQuery}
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

          {busy && (
            <LoadingState
              engine={engine}
              events={events}
              phase={status === 'planning' ? 'planning' : 'running'}
              onCancel={status === 'running' ? reset : undefined}
            />
          )}

          {status === 'error' && error && (
            <div role="alert" className="mt-6 rounded-2xl border border-red-900/40 bg-red-950/20 p-5 animate-fade-in">
              <div className="flex items-start gap-3">
                <AlertCircle className="w-4 h-4 text-red-500 flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-mono text-xs text-red-400 font-medium mb-1">The run didn&apos;t finish</p>
                  <p className="font-mono text-[11px] text-red-300/80 break-words">{error}</p>
                </div>
              </div>
              <button
                onClick={() => { releaseLive(); setStatus('idle'); setError(null) }}
                className="mt-4 flex items-center gap-1.5 font-mono text-[11px] text-red-400 hover:text-red-300 transition-colors"
              >
                <RefreshCcw className="w-3 h-3" /> Edit and try again
              </button>
            </div>
          )}

          {status === 'result' && result && (
            <div ref={resultRef} className="scroll-mt-20">
              <ResultCard result={result} engine={result.engine ?? engine} onReset={reset} />
            </div>
          )}

          {status === 'idle' && (
            <RecentReports
              engine={engine}
              example={EXAMPLES[engine] ?? null}
              history={history}
              onOpen={openReport}
              onClear={handleClearHistory}
            />
          )}
        </div>
      </main>

      <footer className="relative z-10 border-t border-ae-border">
        <div className="max-w-2xl mx-auto px-4 sm:px-6 py-5 flex flex-wrap items-center justify-between gap-3 font-mono text-[10px] text-ae-dim">
          <span>LangGraph · FastAPI · Next.js · Gemini, NVIDIA NIM, OpenRouter · Tavily</span>
          <a
            href={REPO_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-ae-sub hover:text-ae-text transition-colors underline-offset-4 hover:underline"
          >
            Source on GitHub
          </a>
        </div>
      </footer>
    </div>
  )
}
