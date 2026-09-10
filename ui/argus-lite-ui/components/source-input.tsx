'use client'

import { useState } from 'react'
import { type EngineType } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Link2, Plus, Trash2 } from 'lucide-react'

const MAX_SOURCES = 5

const accentMap = {
  research: { color: '#f59e0b', soft: 'rgba(245,158,11,0.07)', border: 'rgba(245,158,11,0.18)' },
  finance:  { color: '#8b5cf6', soft: 'rgba(139,92,246,0.07)', border: 'rgba(139,92,246,0.18)' },
}

/**
 * Optional article links to ground the research in.
 *
 * Collapsed by default: the engine works perfectly well without it, and an
 * always-open URL list would imply it is required.
 */
export default function SourceInput({
  engine,
  urls,
  onChange,
  sourcesOnly,
  onSourcesOnlyChange,
  disabled,
}: {
  engine:              EngineType
  urls:                string[]
  onChange:            (urls: string[]) => void
  sourcesOnly:         boolean
  onSourcesOnlyChange: (value: boolean) => void
  disabled:            boolean
}) {
  const [open, setOpen] = useState(false)
  const a = accentMap[engine]
  const filled = urls.filter((u) => u.trim()).length

  const update = (i: number, value: string) =>
    onChange(urls.map((u, idx) => (idx === i ? value : u)))

  const remove = (i: number) => {
    const next = urls.filter((_, idx) => idx !== i)
    onChange(next)
    if (next.filter((u) => u.trim()).length === 0) onSourcesOnlyChange(false)
  }

  const add = () => {
    if (urls.length < MAX_SOURCES) onChange([...urls, ''])
  }

  return (
    <div className="mt-3">
      <button
        onClick={() => { setOpen((p) => !p); if (!open && urls.length === 0) onChange(['']) }}
        disabled={disabled}
        className={cn(
          'flex items-center gap-2 font-mono text-[11px] transition-colors',
          'text-ae-dim hover:text-ae-sub disabled:opacity-40 disabled:cursor-not-allowed',
        )}
      >
        <Link2 className="w-3 h-3" />
        {open ? 'Hide reference articles' : 'Add reference articles'}
        {filled > 0 && (
          <span
            className="px-1.5 py-0.5 rounded-full text-[9px] border"
            style={{ borderColor: a.border, background: a.soft, color: a.color }}
          >
            {filled}
          </span>
        )}
      </button>

      {open && (
        <div
          className="mt-2.5 rounded-2xl border bg-ae-card overflow-hidden animate-fade-in"
          style={{ borderColor: a.border }}
        >
          <div className="px-4 py-2.5 border-b border-ae-border flex items-center justify-between gap-3">
            <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
              Reference articles
            </span>
            <span className="font-mono text-[9px] text-ae-dim">{urls.length}/{MAX_SOURCES}</span>
          </div>

          {urls.map((url, i) => (
            <div
              key={i}
              className="flex items-center gap-3 px-4 py-2 border-b border-ae-border last:border-0 group"
            >
              <span
                className="font-mono text-[10px] w-4 flex-shrink-0 text-right"
                style={{ color: a.color, opacity: 0.6 }}
              >
                {i + 1}
              </span>
              <input
                value={url}
                onChange={(e) => update(i, e.target.value)}
                placeholder="https://example.com/article"
                disabled={disabled}
                spellCheck={false}
                className={cn(
                  'flex-1 min-w-0 bg-transparent outline-none py-1',
                  'font-mono text-[11px] text-ae-text placeholder-ae-dim',
                  'border-b border-transparent focus:border-ae-border-hi transition-colors',
                  'disabled:opacity-40',
                )}
              />
              <button
                onClick={() => remove(i)}
                disabled={disabled}
                aria-label={`Remove source ${i + 1}`}
                className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-ae-dim hover:text-red-500 transition-all flex-shrink-0 disabled:opacity-0"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}

          <div className="flex items-center justify-between gap-3 px-4 py-2.5 border-t border-ae-border">
            <button
              onClick={add}
              disabled={disabled || urls.length >= MAX_SOURCES}
              className="flex items-center gap-1.5 font-mono text-[11px] text-ae-dim hover:text-ae-sub transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
            >
              <Plus className="w-3 h-3" /> Add link
            </button>

            <label
              className={cn(
                'flex items-center gap-2 font-mono text-[10px] select-none',
                filled > 0 ? 'text-ae-sub cursor-pointer' : 'text-ae-dim cursor-not-allowed',
              )}
              title={
                filled > 0
                  ? 'Skip web search and answer only from these articles'
                  : 'Add at least one link first'
              }
            >
              <input
                type="checkbox"
                checked={sourcesOnly}
                disabled={disabled || filled === 0}
                onChange={(e) => onSourcesOnlyChange(e.target.checked)}
                className="accent-current w-3 h-3"
                style={{ accentColor: a.color }}
              />
              These sources only
            </label>
          </div>
        </div>
      )}
    </div>
  )
}
