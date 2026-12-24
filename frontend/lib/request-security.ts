/** Request-origin and privacy-preserving client identity helpers. */

import { createHmac } from 'node:crypto'
import type { NextRequest } from 'next/server'

/** WebKit upgrades loopback subresources too. Only an explicit local
 * development origin can opt out, never a request or forwarding header. */
export function isHttpLoopback(origin?: string): boolean {
  if (!origin) return false
  try {
    const url = new URL(origin)
    return url.origin === origin && url.protocol === 'http:' &&
      ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

export function isSameOriginRequest(request: NextRequest): boolean {
  if (request.headers.get('sec-fetch-site') === 'cross-site') return false
  const origin = request.headers.get('origin')
  // A standalone server behind a reverse proxy sees its internal hostname.
  // Never infer an allowed origin from client-controlled forwarding headers.
  const allowed = process.env.APP_ORIGIN || request.nextUrl.origin
  return !origin || origin === allowed
}

export function clientRateLimitKey(request: NextRequest): string {
  const forwarded = request.headers.get('x-forwarded-for')?.split(',')[0]
  const candidate =
    request.headers.get('x-railway-client-ip') ||
    request.headers.get('x-real-ip') ||
    forwarded ||
    'unknown'
  const normalized = candidate.trim().slice(0, 100)
  const secret = process.env.RATE_LIMIT_KEY_SECRET || (
    process.env.NODE_ENV !== 'production' ? process.env.SESSION_SECRET : undefined
  )
  if (!secret) throw new Error('RATE_LIMIT_KEY_SECRET environment variable is required')
  return createHmac('sha256', secret).update(normalized).digest('hex')
}
