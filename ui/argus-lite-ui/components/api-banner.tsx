'use client'

import { API_URL } from '@/lib/api'
import { type ApiStatus } from '@/lib/use-api-status'
import { AlertTriangle, Loader2, RefreshCcw } from 'lucide-react'

/**
 * Explains a slow or missing API before the user hits it.
 *
 * The backend runs on a free instance that sleeps when idle, so the first
 * visitor after a quiet spell waits most of a minute for it to wake. Without
 * this the page simply looks broken for that minute.
 */
export default function ApiBanner({ status, onRetry }: { status: ApiStatus; onRetry: () => void }) {
  if (status === 'waking') {
    return (
      <div role="status" className="mb-6 flex items-start gap-3 rounded-xl border border-amber-900/40 bg-amber-950/20 px-4 py-3 animate-fade-in">
        <Loader2 className="w-4 h-4 text-amber-500 flex-shrink-0 mt-0.5 animate-spin" />
        <div className="text-xs leading-relaxed">
          <p className="font-medium text-amber-400">Starting the server</p>
          <p className="text-ae-sub mt-0.5">
            The API runs on a free instance that sleeps when idle and takes up to a minute to wake.
            You can type your question in the meantime, or open an example report below.
          </p>
        </div>
      </div>
    )
  }

  if (status === 'offline' || status === 'degraded') {
    const offline = status === 'offline'
    return (
      <div role="alert" className="mb-6 flex items-start gap-3 rounded-xl border border-red-900/40 bg-red-950/20 px-4 py-3 animate-fade-in">
        <AlertTriangle className="w-4 h-4 text-red-500 flex-shrink-0 mt-0.5" />
        <div className="flex-1 text-xs leading-relaxed">
          <p className="font-medium text-red-400">
            {offline ? "Can't reach the API" : 'No language model is configured'}
          </p>
          <p className="text-ae-sub mt-0.5 break-words">
            {offline
              ? <>No response from <code className="font-mono text-[11px]">{API_URL}</code>. Example reports below still work.</>
              : 'The server is up but has no working LLM provider key, so runs will fail.'}
          </p>
        </div>
        <button
          onClick={onRetry}
          className="flex items-center gap-1.5 font-mono text-[11px] text-red-400 hover:text-red-300 transition-colors flex-shrink-0"
        >
          <RefreshCcw className="w-3 h-3" /> Retry
        </button>
      </div>
    )
  }

  return null
}
