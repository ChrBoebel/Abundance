import { NextRequest } from 'next/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { LocalRateLimiter } from './rate-limit'

describe('LocalRateLimiter', () => {
  it('blocks after the configured budget and resets after the window', () => {
    const limiter = new LocalRateLimiter(2, 1_000)

    expect(limiter.consume('client', 10).success).toBe(true)
    expect(limiter.consume('client', 20).success).toBe(true)
    expect(limiter.consume('client', 30)).toMatchObject({
      success: false,
      remaining: 0,
    })
    expect(limiter.consume('client', 1_011)).toMatchObject({
      success: true,
      remaining: 1,
    })
  })

  it('bounds attacker-controlled identifier storage', () => {
    const limiter = new LocalRateLimiter(1, 60_000, 2)

    limiter.consume('one', 1)
    limiter.consume('two', 1)
    limiter.consume('three', 1)

    expect(limiter.consume('one', 2).success).toBe(true)
  })
})

const authenticate = vi.hoisted(() => vi.fn(async () => true))
// The SDK remembers a blocked client for a while, so every test is another client.
const client = vi.hoisted(() => ({ number: 0 }))
vi.mock('@/lib/auth', () => ({ authenticate, isAuthenticated: async () => true }))
vi.mock('@/lib/session', () => ({ workspaceConfigured: () => true }))
vi.mock('@/lib/model-catalog', () => import('./model-catalog'))
vi.mock('@/lib/request-security', () => ({
  clientRateLimitKey: () => `client-${client.number}`,
  isSameOriginRequest: () => true,
}))
vi.mock('@/lib/rate-limit', () => import('./rate-limit'))

type Answer = (body: string) => Promise<Response>
const silent: Answer = () => new Promise(() => {})
/** Answer like the script of the sliding window: remaining requests and the limit. */
const counted = (remaining: number, limit: number): Answer => async (body) => {
  const answer = { result: [remaining, limit] }
  const command = JSON.parse(body) as unknown[]
  // The SDK sends commands of one tick together and expects one answer for each.
  return Response.json(Array.isArray(command[0]) ? command.map(() => answer) : answer)
}

describe('shared limits with the installed SDK', () => {
  let store: Answer
  const backend = vi.fn(async () => new Response('data: {}\n\n'))

  beforeEach(() => {
    client.number++
    vi.resetModules()
    vi.useFakeTimers({ now: Date.parse('2026-12-24T10:01:00Z') })
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubEnv('UPSTASH_REDIS_REST_URL', 'https://store.invalid')
    vi.stubEnv('UPSTASH_REDIS_REST_TOKEN', 'test-only')
    vi.stubEnv('RESEARCH_BACKEND_URL', 'http://backend.invalid')
    vi.stubEnv('RESEARCH_BACKEND_TOKEN', 'test-only')
    vi.stubGlobal('fetch', (url: string | URL, init?: RequestInit) =>
      String(url).startsWith('https://store.invalid') ? store(String(init?.body)) : backend())
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    authenticate.mockClear()
    backend.mockClear()
  })

  const check = async (kind: 'login' | 'research') => {
    const { checkRateLimit } = await import('./rate-limit')
    const decision = checkRateLimit(kind, 'client')
    await vi.advanceTimersByTimeAsync(1_500)
    return decision
  }
  const send = async (route: 'login' | 'research') => {
    const { POST } = route === 'login'
      ? await import('../app/api/auth/login/route')
      : await import('../app/api/research-runs/stream/route')
    const response = POST(new NextRequest('https://app.invalid/api', {
      method: 'POST',
      body: JSON.stringify(route === 'login' ? { password: 'secret' } : { inquiry: 'A question' }),
    }))
    // Long enough for the timeout and for every retry of the store client.
    await vi.advanceTimersByTimeAsync(20_000)
    return response
  }

  it.each(['login', 'research'] as const)('allows no %s if the store stays silent', async (kind) => {
    store = silent
    expect(await check(kind)).toMatchObject({ success: false, limit: 0, reason: 'configuration' })
  })

  it('keeps counted answers as they are', async () => {
    store = counted(4, 5)
    expect(await check('login')).toMatchObject({ success: true, limit: 5, remaining: 4 })
    store = counted(-1, 10)
    const blocked = await check('research')
    expect(blocked).toMatchObject({ success: false, limit: 10, remaining: 0 })
    expect(blocked.reason).toBeUndefined()
  })

  it('answers 503 without a password check or a paid start', async () => {
    store = silent
    const login = await send('login')
    expect(login.status).toBe(503)
    expect(await login.json()).toEqual({ error: 'Authentication service unavailable' })
    const research = await send('research')
    expect(research.status).toBe(503)
    expect(authenticate).not.toHaveBeenCalled()
    expect(backend).not.toHaveBeenCalled()
  })

  it('answers 429 with a waiting time if the limit is used up', async () => {
    store = counted(-1, 5)
    for (const route of ['login', 'research'] as const) {
      const response = await send(route)
      expect(response.status).toBe(429)
      expect(Number(response.headers.get('Retry-After'))).toBeGreaterThan(0)
    }
    expect(authenticate).not.toHaveBeenCalled()
    expect(backend).not.toHaveBeenCalled()
  })

  it('starts nothing if the store fails', async () => {
    store = async () => { throw new TypeError('no connection') }
    expect((await send('login')).status).toBeGreaterThanOrEqual(500)
    expect((await send('research')).status).toBeGreaterThanOrEqual(500)
    expect(authenticate).not.toHaveBeenCalled()
    expect(backend).not.toHaveBeenCalled()
  })

  it('starts a run after a real check', async () => {
    store = counted(4, 10)
    expect((await send('research')).status).toBe(200)
    expect(backend).toHaveBeenCalledTimes(1)
  })

  it('needs the store in production only', async () => {
    vi.stubEnv('UPSTASH_REDIS_REST_URL', '')
    expect(await check('login')).toMatchObject({ success: false, reason: 'configuration' })
    vi.resetModules()
    vi.stubEnv('NODE_ENV', 'development')
    expect(await check('login')).toMatchObject({ success: true, limit: 5, reason: 'local' })
  })
})
