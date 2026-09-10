'use client'

import { useState } from 'react'
import { type EngineType, type UsedSource } from '@/lib/api'
import { cn } from '@/lib/utils'
import { BookMarked, ChevronDown, ExternalLink, Globe, Layers } from 'lucide-react'

const accentMap = {
  research: { color: '#f59e0b', soft: 'rgba(245,158,11,0.07)', border: 'rgba(245,158,11,0.18)' },
  finance:  { color: '#8b5cf6', soft: 'rgba(139,92,246,0.07)', border: 'rgba(139,92,246,0.18)' },
}

/** example.com/some/path -> example.com */
function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/**
 * Where the report came from.
 *
 * Built from what the Researcher actually consulted, not from citations left
 * in the prose -- those pass through a reviewer and a formatter rewrite, and
 * routinely do not survive.
 */
export default function SourcesPanel({
  sources,
  engine,
}: {
  sources: UsedSource[]
  engine:  EngineType
}) {
  const [open, setOpen] = useState(false)
  const a = accentMap[engine]

  if (!sources.length) return null

  const articles = sources.filter((s) => s.kind === 'article')
  const web      = sources.filter((s) => s.kind !== 'article')

  const renderGroup = (items: UsedSource[], label: string, Icon: typeof Globe) => {
    if (!items.length) return null
    return (
      <div>
        <div className="flex items-center gap-1.5 px-4 pt-3 pb-1.5">
          <Icon className="w-2.5 h-2.5 flex-shrink-0" style={{ color: a.color, opacity: 0.7 }} />
          <span className="font-mono text-[9px] uppercase tracking-[0.2em] text-ae-dim">
            {label} · {items.length}
          </span>
        </div>
        {items.map((source) => (
          <a
            key={source.url}
            href={source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-start gap-2.5 px-4 py-2 hover:bg-ae-card-hi transition-colors group border-l-2 border-transparent"
            style={{ borderLeftColor: 'transparent' }}
            onMouseEnter={(e) => { e.currentTarget.style.borderLeftColor = a.color }}
            onMouseLeave={(e) => { e.currentTarget.style.borderLeftColor = 'transparent' }}
          >
            <ExternalLink
              className="w-3 h-3 flex-shrink-0 mt-0.5 text-ae-dim group-hover:text-ae-sub transition-colors"
            />
            <span className="min-w-0 flex-1">
              <span className="block text-[11px] text-ae-sub leading-snug group-hover:text-ae-text transition-colors line-clamp-2">
                {source.title || source.url}
              </span>
              <span className="block font-mono text-[9px] text-ae-dim truncate mt-0.5">
                {hostOf(source.url)}
              </span>
            </span>
          </a>
        ))}
      </div>
    )
  }

  return (
    <div className="mt-7">
      {/* One bordered block, accented in the engine colour, so it reads as a
          deliberate part of the report rather than a footnote people skim past. */}
      <div
        className="rounded-xl border overflow-hidden transition-colors duration-200"
        style={{ borderColor: open ? a.border : '#222228' }}
      >
        <button
          onClick={() => setOpen((prev) => !prev)}
          aria-expanded={open}
          className="w-full flex items-center gap-2.5 px-4 py-3 hover:bg-ae-card-hi transition-colors"
          style={{ background: open ? a.soft : 'transparent' }}
        >
          <Layers className="w-3.5 h-3.5 flex-shrink-0" style={{ color: a.color }} />

          <span className="font-outfit text-xs font-medium text-ae-text">Sources used</span>

          <span
            className="px-2 py-0.5 rounded-full font-mono text-[10px] border flex-shrink-0"
            style={{ borderColor: a.border, background: a.soft, color: a.color }}
          >
            {sources.length}
          </span>

          {articles.length > 0 && (
            <span
              className="hidden sm:inline font-mono text-[9px] uppercase tracking-wider flex-shrink-0"
              style={{ color: a.color, opacity: 0.7 }}
            >
              {articles.length} yours
            </span>
          )}

          <ChevronDown
            className={cn(
              'w-3.5 h-3.5 ml-auto flex-shrink-0 text-ae-dim transition-transform duration-200',
              open && 'rotate-180',
            )}
          />
        </button>

        {open && (
          <div className="border-t border-ae-border animate-fade-in">
            {renderGroup(articles, 'Your reference articles', BookMarked)}
            {renderGroup(web, 'Web sources', Globe)}
            <div className="h-2" />
          </div>
        )}
      </div>
    </div>
  )
}
