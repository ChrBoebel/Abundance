import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { clientRateLimitKey, isHttpLoopback, isSameOriginRequest } from './request-security'

const originalSecret = process.env.SESSION_SECRET

afterEach(() => {
  vi.unstubAllEnvs()
  process.env.SESSION_SECRET = originalSecret
})

describe('isHttpLoopback', () => {
  it.each(['http://127.0.0.1:4292', 'http://localhost:4290', 'http://[::1]'])(
    'lets the local HTTP demo load its assets at %s',
    (origin) => expect(isHttpLoopback(origin)).toBe(true),
  )

  it.each([
    undefined, '', 'not a URL', 'https://localhost', 'http://localhost.example',
    'http://other.example@localhost', 'http://127.0.0.1:4290/path', 'http://abundance.example',
  ])('keeps the production upgrade policy for %s', (origin) => {
    expect(isHttpLoopback(origin)).toBe(false)
  })
})

describe('isSameOriginRequest', () => {
  it('accepts same-origin browser requests', () => {
    const request = new NextRequest('https://abundance.example/api/action', {
      headers: {
        origin: 'https://abundance.example',
        'sec-fetch-site': 'same-origin',
      },
    })

    expect(isSameOriginRequest(request)).toBe(true)
  })

  it('compares browser origins to the exact configured public origin behind a proxy', () => {
    vi.stubEnv('APP_ORIGIN', 'https://abundance.example')
    const request = (origin: string) => new NextRequest('http://localhost:3000/api/action', {
      headers: { origin, 'x-forwarded-host': 'other.example' },
    })
    expect(isSameOriginRequest(request('https://abundance.example'))).toBe(true)
    expect(isSameOriginRequest(request('https://other.example'))).toBe(false)
    expect(isSameOriginRequest(request('http://localhost:3000'))).toBe(false)
    expect(isSameOriginRequest(request('http://abundance.example'))).toBe(false)
  })

  it('rejects cross-site requests', () => {
    const request = new NextRequest('https://abundance.example/api/action', {
      headers: {
        origin: 'https://attacker.example',
        'sec-fetch-site': 'cross-site',
      },
    })

    expect(isSameOriginRequest(request)).toBe(false)
  })
})

describe('clientRateLimitKey', () => {
  it('is stable without retaining the raw client address', () => {
    process.env.SESSION_SECRET = 'a-secure-test-session-secret-of-32-characters'
    const request = new NextRequest('https://abundance.example/api/action', {
      headers: { 'x-railway-client-ip': '203.0.113.42' },
    })

    const first = clientRateLimitKey(request)
    const second = clientRateLimitKey(request)

    expect(first).toBe(second)
    expect(first).toHaveLength(64)
    expect(first).not.toContain('203.0.113.42')
  })
})
