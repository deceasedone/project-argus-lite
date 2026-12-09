'use client'

import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm     from 'remark-gfm'
import { type EngineResult, type EngineType } from '@/lib/api'
import { formatDate, formatDuration, reportFilename, toMarkdown } from '@/lib/reports'
import SourcesPanel from '@/components/sources-panel'
import { cn } from '@/lib/utils'
import {
  BookOpen, Check, CheckCircle2, Clock, Copy, Download, History, Link2 as LinkIcon, RotateCcw, Zap,
} from 'lucide-react'

const accentMap = {
  research: {
    color:  '#f59e0b',
    soft:   'rgba(245,158,11,0.07)',
    border: 'rgba(245,158,11,0.14)',
    label:  'Research Engine',
  },
  finance: {
    color:  '#8b5cf6',
    soft:   'rgba(139,92,246,0.07)',
    border: 'rgba(139,92,246,0.14)',
    label:  'Financial Analyst',
  },
}

const chip = 'flex items-center gap-1.5 px-3 py-1 rounded-full font-mono text-[10px] border'
const action = cn(
  'flex items-center gap-1.5 font-outfit text-xs px-3 py-1.5 rounded-xl border border-ae-border',
  'text-ae-sub hover:text-ae-text hover:border-ae-border-hi transition-all duration-150',
  'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ae-border-hi',
)

export default function ResultCard({
  result,
  engine,
  onReset,
}: {
  result:  EngineResult
  engine:  EngineType
  onReset: () => void
}) {
  const [copied, setCopied] = useState(false)
  const a        = accentMap[engine]
  const report   = result.final_report.replace(/\\n/g, '\n')
  const duration = formatDuration(result.duration_ms)
  const created  = formatDate(result.created_at)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(toMarkdown({ ...result, engine }))
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // Clipboard blocked (insecure origin or denied): Download still works.
    }
  }

  const download = () => {
    const blob = new Blob([toMarkdown({ ...result, engine })], { type: 'text/markdown;charset=utf-8' })
    const url  = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = reportFilename(result)
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="mt-8 space-y-4 animate-fade-up">

      {/* Provenance: never let a stored report pass for a fresh run */}
      {result.origin && (
        <div
          className="flex items-start gap-2.5 rounded-xl border px-4 py-3 text-xs leading-relaxed"
          style={{ borderColor: a.border, background: a.soft }}
        >
          {result.origin === 'example'
            ? <BookOpen className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" style={{ color: a.color }} />
            : <History  className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" style={{ color: a.color }} />}
          <p className="text-ae-sub">
            {result.origin === 'example'
              ? <>Example report, produced by a real run{created && <> on {created}</>}. Nothing was run just now.</>
              : <>From your history{created && <>, run on {created}</>}. Web results may have changed since.</>}
            {result.query && <span className="block mt-1 text-ae-text">“{result.query}”</span>}
          </p>
        </div>
      )}

      {/* Meta bar */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 mr-1">
            <CheckCircle2 className="w-3.5 h-3.5 flex-shrink-0" style={{ color: a.color }} />
            <span className="font-outfit text-xs text-ae-sub font-medium">Analysis complete</span>
          </div>

          <div className={chip} style={{ borderColor: a.border, background: a.soft, color: a.color }}>
            <Zap className="w-2.5 h-2.5" />
            {result.iterations} iteration{result.iterations !== 1 ? 's' : ''}
          </div>

          {result.sources?.length > 0 && (
            <div className={cn(chip, 'border-ae-border text-ae-dim')}>
              <LinkIcon className="w-2.5 h-2.5" />
              {result.sources.length} source{result.sources.length !== 1 ? 's' : ''}
            </div>
          )}

          {duration && (
            <div className={cn(chip, 'border-ae-border text-ae-dim')} title="Planning plus research">
              <Clock className="w-2.5 h-2.5" />
              {duration}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button onClick={copy} className={action} aria-label="Copy report as Markdown">
            {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
            <span className="hidden sm:inline">{copied ? 'Copied' : 'Copy'}</span>
          </button>
          <button onClick={download} className={action} aria-label="Download report as a Markdown file">
            <Download className="w-3 h-3" />
            <span className="hidden sm:inline">.md</span>
          </button>
          <button onClick={onReset} className={action}>
            <RotateCcw className="w-3 h-3" />
            New query
          </button>
        </div>
      </div>

      {/* Report */}
      <div
        className={cn(
          'rounded-2xl border p-5 sm:p-8 bg-ae-card',
          engine === 'finance' && 'finance-md'
        )}
        style={{ borderColor: a.border }}
      >
        <div
          className="h-px w-full mb-7 rounded-full"
          style={{ background: `linear-gradient(to right, ${a.color}60, ${a.color}15, transparent)` }}
        />

        <div className="md">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{report}</ReactMarkdown>
        </div>

        <SourcesPanel sources={result.sources ?? []} engine={engine} />

        {engine === 'finance' && (
          <p className="mt-6 font-mono text-[10px] text-ae-dim leading-relaxed">
            AI-generated from public market data. Not financial advice. Figures may be delayed or incomplete.
          </p>
        )}

        <div className="mt-8 pt-5 border-t border-ae-border flex items-center gap-2">
          <span className="font-mono text-[9px] text-ae-dim uppercase tracking-widest">
            Project Argus Lite
          </span>
          <span className="text-ae-border mx-1">·</span>
          <span className="font-mono text-[9px] uppercase tracking-widest" style={{ color: a.color, opacity: 0.7 }}>
            {a.label}
          </span>
        </div>
      </div>
    </div>
  )
}
