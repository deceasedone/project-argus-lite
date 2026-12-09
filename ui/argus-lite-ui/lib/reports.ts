import { type EngineResult, type EngineType } from '@/lib/api'

/** 161_000 -> "2m 41s", 48_200 -> "48s". */
export function formatDuration(ms?: number): string | null {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return null
  const total = Math.round(ms / 1000)
  if (total < 60) return `${Math.max(total, 1)}s`
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return seconds ? `${minutes}m ${seconds}s` : `${minutes}m`
}

/** "3 Dec 2026" in the reader's locale. */
export function formatDate(iso?: string): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

/** "how do solid-state batteries…" -> "how-do-solid-state-batteries" */
function slug(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60) || 'argus-report'
}

export function reportFilename(result: EngineResult): string {
  return `${slug(result.query ?? 'argus-report')}.md`
}

/**
 * The report as a standalone Markdown document: the question, when it was
 * produced, the report itself, and every source the agents consulted. The
 * sources are appended because inline citations often do not survive the
 * reviewer and formatter rewrites.
 */
export function toMarkdown(result: EngineResult): string {
  const lines: string[] = []

  if (result.query) lines.push(`# ${result.query}`, '')

  const meta = [
    result.engine === 'finance' ? 'Financial analysis' : 'Research report',
    formatDate(result.created_at),
    formatDuration(result.duration_ms) && `generated in ${formatDuration(result.duration_ms)}`,
    'Project Argus Lite',
  ].filter(Boolean)
  lines.push(`_${meta.join(' · ')}_`, '')

  lines.push(result.final_report.trim(), '')

  if (result.sources.length) {
    lines.push('---', '', '## Sources', '')
    for (const source of result.sources) {
      const tag = source.kind === 'article' ? ' _(your reference)_' : ''
      lines.push(`- [${source.title || source.url}](${source.url})${tag}`)
    }
    lines.push('')
  }

  if (result.engine === 'finance') {
    lines.push('> AI-generated from public market data. Not financial advice.', '')
  }

  return lines.join('\n')
}

// --------------------------------------------------------------------------
// History: reports this browser has produced, kept in localStorage.
//
// Per-browser on purpose. Nothing is shared between visitors and nothing is
// matched against new questions -- it is the user's own list of what they ran,
// each entry dated so it is never mistaken for a fresh result.
// --------------------------------------------------------------------------

const HISTORY_KEY = 'argus.history.v1'
const HISTORY_LIMIT = 8

export interface HistoryEntry extends EngineResult {
  id:         string
  query:      string
  engine:     EngineType
  created_at: string
}

export function loadHistory(): HistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((e) => e && e.id && e.final_report) : []
  } catch {
    // Private mode, blocked storage, or corrupt JSON: behave as empty.
    return []
  }
}

export function saveToHistory(entry: Omit<HistoryEntry, 'id'>): HistoryEntry[] {
  const record: HistoryEntry = {
    ...entry,
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
  }
  const next = [record, ...loadHistory()].slice(0, HISTORY_LIMIT)
  try {
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(next))
  } catch {
    // Quota exceeded or storage blocked: keep the in-memory list only.
  }
  return next
}

export function clearHistory(): void {
  try {
    window.localStorage.removeItem(HISTORY_KEY)
  } catch {
    // Nothing to clear.
  }
}
