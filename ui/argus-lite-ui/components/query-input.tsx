'use client'

import { useEffect, useRef, useState } from 'react'
import { type EngineType } from '@/lib/api'
import { cn } from '@/lib/utils'
import { ArrowUpRight, Loader2 } from 'lucide-react'

// Mirrors the API's validation, so the button never sends what the server
// would reject with a 422.
const MIN_CHARS = 3
const MAX_CHARS = 2000

const placeholders: Record<EngineType, string> = {
  research: 'e.g., How do solid-state batteries differ from lithium-ion batteries?',
  finance:  'e.g., Compare NVDA and AMD: recent performance, valuation and outlook.',
}

const accentMap = {
  research: {
    accentBorder: 'rgba(245,158,11,0.22)',
    focusShadow:  '0 0 0 1px rgba(245,158,11,0.3), 0 4px 40px rgba(245,158,11,0.06)',
    btnBg:        'linear-gradient(135deg,#f59e0b,#d97706)',
    btnColor:     '#1a0f00',
  },
  finance: {
    accentBorder: 'rgba(139,92,246,0.22)',
    focusShadow:  '0 0 0 1px rgba(139,92,246,0.3), 0 4px 40px rgba(139,92,246,0.06)',
    btnBg:        'linear-gradient(135deg,#8b5cf6,#7c3aed)',
    btnColor:     '#f0ecff',
  },
}

export default function QueryInput({
  engine,
  value,
  onChange,
  onSubmit,
  isLoading,
}: {
  engine:    EngineType
  /** Owned by the page, so the question survives errors, cancels and new runs. */
  value:     string
  onChange:  (value: string) => void
  onSubmit:  (q: string) => void
  isLoading: boolean
}) {
  const [focused, setFocused] = useState(false)
  // ⌘ on Apple platforms, Ctrl elsewhere. Resolved after mount: the server has
  // no idea what the visitor is running.
  const [modKey, setModKey] = useState('Ctrl')
  const ref = useRef<HTMLTextAreaElement>(null)
  const a   = accentMap[engine]

  const trimmed  = value.trim()
  const tooShort = trimmed.length < MIN_CHARS
  const blocked  = tooShort || isLoading

  useEffect(() => {
    if (/Mac|iPhone|iPad/.test(navigator.userAgent)) setModKey('⌘')
  }, [])

  // Keep the textarea sized to its content, including when the value is
  // restored from state rather than typed.
  useEffect(() => {
    const el = ref.current
    if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight, 180)}px` }
  }, [value])

  const submit = () => { if (!blocked) onSubmit(trimmed) }

  const handleKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit() }
  }

  return (
    <div
      className="rounded-2xl border bg-ae-card transition-all duration-300 overflow-hidden animate-fade-up"
      style={{
        borderColor: focused ? a.accentBorder : '#222228',
        boxShadow:   focused ? a.focusShadow : 'none',
      }}
    >
      <textarea
        ref={ref}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={handleKey}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        placeholder={placeholders[engine]}
        aria-label="Your question"
        maxLength={MAX_CHARS}
        disabled={isLoading}
        rows={3}
        className={cn(
          'w-full bg-transparent px-5 pt-5 pb-2 text-sm leading-relaxed',
          'text-ae-text placeholder-ae-dim font-sans',
          'outline-none resize-none',
          'disabled:opacity-40 disabled:cursor-not-allowed'
        )}
      />

      <div className="flex items-center justify-between gap-3 px-5 pb-4 pt-1">
        <span className="font-mono text-[10px] text-ae-dim select-none">
          {value.length > MAX_CHARS * 0.9 ? (
            <span className="tabular-nums">{value.length}/{MAX_CHARS}</span>
          ) : (
            <>
              <kbd className="px-1.5 py-0.5 rounded border border-ae-border text-[9px] font-mono bg-ae-surface">{modKey}</kbd>
              {' + '}
              <kbd className="px-1.5 py-0.5 rounded border border-ae-border text-[9px] font-mono bg-ae-surface">Enter</kbd>
              {' to plan'}
            </>
          )}
        </span>

        <button
          onClick={submit}
          disabled={blocked}
          title={tooShort && !isLoading ? `Type at least ${MIN_CHARS} characters` : undefined}
          className={cn(
            'flex items-center gap-2 px-4 py-2 rounded-xl font-outfit text-xs font-semibold',
            'transition-all duration-200',
            'disabled:opacity-35 disabled:cursor-not-allowed',
            'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2',
            !blocked && 'hover:opacity-90 hover:scale-[1.02] active:scale-[0.98]'
          )}
          style={{
            background: blocked ? '#1c1c22' : a.btnBg,
            color:      blocked ? '#44424e' : a.btnColor,
          }}
        >
          {isLoading ? (
            <><Loader2 className="w-3.5 h-3.5 animate-spin" /> Planning…</>
          ) : (
            <><ArrowUpRight className="w-3.5 h-3.5" /> Draft plan</>
          )}
        </button>
      </div>
    </div>
  )
}
