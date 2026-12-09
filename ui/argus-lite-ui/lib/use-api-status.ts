'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { getHealth, type Health } from '@/lib/api'

/**
 * checking -> first request in flight, not yet slow
 * waking   -> no answer after WAKING_AFTER_MS: almost certainly a free-tier
 *             instance cold-starting, which takes most of a minute
 * online   -> healthy, at least one LLM provider configured
 * degraded -> up, but no LLM provider is usable
 * offline  -> unreachable, or gave up waiting
 */
export type ApiStatus = 'checking' | 'waking' | 'online' | 'degraded' | 'offline'

const WAKING_AFTER_MS = 2_500
// Render's free tier can take ~50s to wake; give it some headroom.
const GIVE_UP_AFTER_MS = 90_000

export function useApiStatus() {
  const [status, setStatus] = useState<ApiStatus>('checking')
  const [health, setHealth] = useState<Health | null>(null)
  const inFlight = useRef<AbortController | null>(null)

  const check = useCallback(async () => {
    inFlight.current?.abort()
    const controller = new AbortController()
    inFlight.current = controller

    setStatus('checking')
    const slow    = setTimeout(() => setStatus('waking'), WAKING_AFTER_MS)
    const giveUp  = setTimeout(() => controller.abort(), GIVE_UP_AFTER_MS)

    try {
      const result = await getHealth(controller.signal)
      setHealth(result)
      setStatus(result.status === 'ok' ? 'online' : 'degraded')
    } catch {
      if (inFlight.current === controller) setStatus('offline')
    } finally {
      clearTimeout(slow)
      clearTimeout(giveUp)
    }
  }, [])

  useEffect(() => {
    check()
    return () => inFlight.current?.abort()
  }, [check])

  return { status, health, retry: check }
}
