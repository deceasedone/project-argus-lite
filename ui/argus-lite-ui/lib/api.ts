export type EngineType = 'research' | 'finance'

/** A source the agents actually consulted, for attribution. */
export interface UsedSource {
  title: string
  url:   string
  kind:  'article' | 'web'
}

export interface EngineResult {
  final_report: string
  iterations:   number
  sources:      UsedSource[]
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
}

/** Events pushed by POST /run over SSE, one per agent node. */
export type TraceEvent =
  | { type: 'start';    engine: EngineType; thread_id: string }
  | { type: 'node';     node: string; label: string; detail?: string; plan?: string[]; revising?: boolean }
  | { type: 'complete'; final_report: string; iterations: number; sources: UsedSource[] }
  | { type: 'error';    message: string }

const API_URL  = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'
const API_BASE = `${API_URL}/api/v1`

/** FastAPI puts the human-readable message in `detail`. */
async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string') return body.detail
    if (Array.isArray(body?.detail)) return body.detail.map((d: any) => d.msg).join('; ')
    return JSON.stringify(body)
  } catch {
    return response.statusText || `Request failed with ${response.status}`
  }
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
    throw new Error(`Cannot reach the backend. Ensure the API is running at ${API_BASE}`)
  }

  if (!response.ok) throw new Error(await readError(response))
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
  params:  { engine: EngineType; threadId: string; plan: string[]; sourcesOnly?: boolean },
  onEvent: (event: TraceEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/run`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        engine:       params.engine,
        thread_id:    params.threadId,
        plan:         params.plan,
        sources_only: params.sourcesOnly ?? false,
      }),
      signal,
    })
  } catch (err) {
    if ((err as Error)?.name === 'AbortError') return
    throw new Error(`Cannot reach the backend. Ensure the API is running at ${API_BASE}`)
  }

  if (!response.ok) throw new Error(await readError(response))
  if (!response.body) throw new Error('The backend returned an empty stream.')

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
 * One-shot, non-streaming run. Kept for the legacy endpoints; the UI uses
 * planQuery + streamRun so the user sees progress instead of a blank spinner.
 */
export async function runEngine(engine: EngineType, query: string): Promise<EngineResult> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/${engine}`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ query }),
    })
  } catch {
    throw new Error(`Cannot reach the backend. Ensure the API is running at ${API_BASE}`)
  }

  if (!response.ok) throw new Error(await readError(response))
  return response.json() as Promise<EngineResult>
}
