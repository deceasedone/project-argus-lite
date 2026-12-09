export type EngineType = 'research' | 'finance'

/** A source the agents actually consulted, for attribution. */
export interface UsedSource {
  title: string
  url:   string
  kind:  'article' | 'web'
}

/** A finished report, whether from this run, the history, or an example. */
export interface EngineResult {
  final_report: string
  iterations:   number
  sources:      UsedSource[]
  query?:       string
  engine?:      EngineType
  /** Planning plus research, in milliseconds. */
  duration_ms?: number
  /** ISO timestamp of when the report was produced. */
  created_at?:  string
  /** Where this report came from, when it is not a fresh run. */
  origin?:      'history' | 'example'
}

/** Per-URL outcome of fetching a user-supplied article. */
export interface SourceStatus {
  url:    string
  ok:     boolean
  title:  string
  chars:  number
  chunks: number
  error:  string
}

export interface PlanResult {
  thread_id:        string
  engine:           EngineType
  query:            string
  plan:             string[]
  sources:          SourceStatus[]
  sources_only:     boolean
  /** False when article URLs were given but none could be indexed. */
  grounding_active: boolean
  planning_ms:      number
}

/** Events pushed by POST /run over SSE, one per agent node. */
export type TraceEvent =
  | { type: 'start';    engine: EngineType; thread_id: string }
  | {
      type:        'node'
      node:        string
      label:       string
      detail?:     string
      plan?:       string[]
      revising?:   boolean
      /** How long this node took, in milliseconds. */
      elapsed_ms?: number
    }
  | { type: 'complete'; final_report: string; iterations: number; sources: UsedSource[]; duration_ms: number }
  | { type: 'error';    message: string }

export interface Health {
  status:         'ok' | 'degraded'
  provider_chain: string[]
  active_models:  Record<string, string>
  web_search:     boolean
}

export const API_URL  = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'
const API_BASE = `${API_URL}/api/v1`

/** An HTTP failure, carrying what the UI needs to explain it. */
export class ApiError extends Error {
  status:      number
  /** Seconds to wait, when the server said so (429 Retry-After). */
  retryAfter?: number

  constructor(message: string, status: number, retryAfter?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

const UNREACHABLE = `Can't reach the API at ${API_URL}. If it was idle, it may still be starting up — try again in a moment.`

/** FastAPI puts the human-readable message in `detail`. */
async function toApiError(response: Response): Promise<ApiError> {
  let message = response.statusText || `Request failed with ${response.status}`
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string') message = body.detail
    else if (Array.isArray(body?.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join('; ')
  } catch {
    // Non-JSON error body: keep the status text.
  }
  const retry = Number(response.headers.get('Retry-After'))
  return new ApiError(message, response.status, Number.isFinite(retry) && retry > 0 ? retry : undefined)
}

/**
 * What the server can do right now. Used on page load to detect a sleeping
 * free-tier instance, which can take most of a minute to answer.
 */
export async function getHealth(signal?: AbortSignal): Promise<Health> {
  const response = await fetch(`${API_BASE}/health`, { signal, cache: 'no-store' })
  if (!response.ok) throw await toApiError(response)
  return response.json() as Promise<Health>
}

/**
 * Step 1 of the interactive flow: run only the Planner agent.
 * Returns the proposed steps plus a thread_id identifying the paused run.
 */
export async function planQuery(
  engine: EngineType,
  query: string,
  sourceUrls: string[] = [],
  sourcesOnly = false,
): Promise<PlanResult> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/plan`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        engine,
        query,
        source_urls:  sourceUrls,
        sources_only: sourcesOnly,
      }),
    })
  } catch {
    throw new Error(UNREACHABLE)
  }

  if (!response.ok) throw await toApiError(response)
  return response.json() as Promise<PlanResult>
}

/**
 * Step 2: resume the paused run with the plan the user approved, streaming
 * each agent's progress back as it happens.
 *
 * EventSource can't issue a POST, so this reads the SSE body off fetch
 * directly. Lines that aren't `data:` (the server's `: keepalive` comments)
 * are skipped, which is exactly what the SSE spec says to do with them.
 */
export async function streamRun(
  params:  { engine: EngineType; threadId: string; plan: string[] },
  onEvent: (event: TraceEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/run`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        engine:    params.engine,
        thread_id: params.threadId,
        plan:      params.plan,
      }),
      signal,
    })
  } catch (err) {
    if ((err as Error)?.name === 'AbortError') return
    throw new Error(UNREACHABLE)
  }

  if (!response.ok) throw await toApiError(response)
  if (!response.body) throw new Error('The API returned an empty stream.')

  const reader  = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer    = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })

      // SSE frames are separated by a blank line. Anything after the last
      // separator is a partial frame; keep it for the next chunk.
      const frames = buffer.split('\n\n')
      buffer = frames.pop() ?? ''

      for (const frame of frames) {
        for (const line of frame.split('\n')) {
          if (!line.startsWith('data:')) continue
          try {
            onEvent(JSON.parse(line.slice(5).trim()) as TraceEvent)
          } catch {
            // A malformed frame shouldn't kill an otherwise healthy run.
          }
        }
      }
    }
  } catch (err) {
    if ((err as Error)?.name !== 'AbortError') throw err
  } finally {
    reader.releaseLock()
  }
}

/**
 * Stop a run, or release a plan that won't be run. Fire-and-forget:
 * `keepalive` lets the request finish even if the page is closing.
 */
export function cancelRun(threadId: string): void {
  fetch(`${API_BASE}/cancel`, {
    method:    'POST',
    headers:   { 'Content-Type': 'application/json' },
    body:      JSON.stringify({ thread_id: threadId }),
    keepalive: true,
  }).catch(() => {
    // Best effort. The server also releases abandoned plans on a timer.
  })
}
