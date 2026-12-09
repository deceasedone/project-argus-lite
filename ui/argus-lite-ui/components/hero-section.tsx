import { type EngineType } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Globe, TrendingUp } from 'lucide-react'

interface Step {
  title:  string
  detail: string
}

const config = {
  research: {
    icon:        Globe,
    tag:         'Research engine',
    headline:    'Web Research',
    headlineSub: 'Engine',
    body:        'Five specialised agents plan the research, search the live web and any articles you provide, check the findings for gaps, and write a report that lists every source it used.',
    steps: [
      { title: 'Plan',        detail: 'An agent drafts the searches' },
      { title: 'You approve', detail: 'Edit or remove steps before anything runs' },
      { title: 'Research',    detail: 'Web and your articles; a reviewer can send it back' },
      { title: 'Report',      detail: 'Written up, with every source listed' },
    ] as Step[],
    accent:       '#f59e0b',
    accentSoft:   'rgba(245,158,11,0.07)',
    accentBorder: 'rgba(245,158,11,0.18)',
    gradient:     'from-amber-500 to-orange-500',
    note:         null as string | null,
  },
  finance: {
    icon:        TrendingUp,
    tag:         'Financial analyst',
    headline:    'Financial',
    headlineSub: 'Analyst Engine',
    body:        'Agents find the companies in your question, pull live quotes and recent news for each, and write an investment analysis with a Buy / Hold / Sell call and links to everything it read.',
    steps: [
      { title: 'Tickers',     detail: 'An agent finds the companies you mean' },
      { title: 'You approve', detail: 'Fix any ticker it got wrong' },
      { title: 'Market data', detail: 'Live quotes and recent news per ticker' },
      { title: 'Analysis',    detail: 'Buy / Hold / Sell, with sources' },
    ] as Step[],
    accent:       '#8b5cf6',
    accentSoft:   'rgba(139,92,246,0.07)',
    accentBorder: 'rgba(139,92,246,0.18)',
    gradient:     'from-violet-500 to-purple-600',
    note:         'AI-generated from public market data. Not financial advice.',
  },
}

export default function HeroSection({ engine }: { engine: EngineType }) {
  const c = config[engine]
  const Icon = c.icon

  return (
    <section className="mb-10 animate-fade-up">

      {/* Tag row */}
      <div className="flex items-center gap-3 mb-6">
        <div
          className="w-8 h-8 rounded-xl flex items-center justify-center flex-shrink-0"
          style={{ background: c.accentSoft, border: `1px solid ${c.accentBorder}` }}
        >
          <Icon className="w-4 h-4" style={{ color: c.accent }} />
        </div>
        <span
          className="font-mono text-[10px] uppercase tracking-[0.22em] font-medium"
          style={{ color: c.accent }}
        >
          {c.tag}
        </span>
      </div>

      {/* Headline */}
      <h1
        className="font-outfit text-[2.5rem] sm:text-[3.5rem] leading-[1.02] tracking-[-0.035em] mb-4 text-balance"
        style={{ fontWeight: 800 }}
      >
        <span className="text-ae-text">{c.headline}{' '}</span>
        <span className={cn('bg-gradient-to-r bg-clip-text text-transparent', c.gradient)}>
          {c.headlineSub}
        </span>
      </h1>

      <p className="text-ae-sub text-sm leading-relaxed max-w-xl mb-7">
        {c.body}
      </p>

      {/* How a run works. A real sequence, so the numbers mean something. */}
      <ol className="grid grid-cols-2 sm:grid-cols-4 gap-px rounded-xl overflow-hidden border border-ae-border bg-ae-border">
        {c.steps.map((step, i) => {
          const isGate = i === 1
          return (
            <li
              key={step.title}
              className="bg-ae-card px-3.5 py-3"
              style={isGate ? { background: c.accentSoft } : undefined}
            >
              <div className="flex items-baseline gap-2 mb-1">
                <span className="font-mono text-[10px]" style={{ color: c.accent }}>
                  {i + 1}
                </span>
                <span
                  className="font-outfit text-[13px] font-semibold leading-tight"
                  style={{ color: isGate ? c.accent : undefined }}
                >
                  {step.title}
                </span>
              </div>
              <p className="text-[11px] leading-snug text-ae-dim">{step.detail}</p>
            </li>
          )
        })}
      </ol>

      {c.note && (
        <p className="mt-3 font-mono text-[10px] text-ae-dim">{c.note}</p>
      )}
    </section>
  )
}
