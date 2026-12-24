import { Redis } from '@upstash/redis'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { startUpstash } from './upstash-fixture.mjs'

const client = 'a'.repeat(64)
let upstash
let limits

beforeEach(async () => {
  upstash = await startUpstash()
  vi.stubEnv('NODE_ENV', 'production')
  for (const [name, value] of Object.entries(upstash.env)) vi.stubEnv(name, value)
  vi.resetModules()
  limits = await import('../lib/rate-limit')
})
afterEach(async () => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
  await upstash.close()
})

it('serves the real SDK with the limits of the app', async () => {
  // Fixed time, or a window could end between two calls. Timers stay real for the network.
  vi.useFakeTimers({ toFake: ['Date'], now: Date.parse('2026-12-24T10:01:00Z') })
  const ask = (kind) => limits.checkRateLimit(kind, client)
  for (const remaining of [4, 3, 2, 1, 0]) {
    expect(await ask('login')).toMatchObject({ success: true, limit: 5, remaining })
  }
  expect(await ask('login')).toMatchObject({ success: false, limit: 5, remaining: 0 })
  expect(await limits.checkRateLimit('login', 'b'.repeat(64))).toMatchObject({ success: true, remaining: 4 })
  await limits.resetRateLimit('login', client)
  expect(await ask('login')).toMatchObject({ success: true, remaining: 4 })

  for (let i = 0; i < 10; i++) expect((await ask('research')).success).toBe(true)
  expect((await ask('research')).success).toBe(false)
  // Halfway through the next minute half of the earlier ten still count.
  vi.setSystemTime(Date.parse('2026-12-24T10:02:30Z'))
  expect(await ask('research')).toMatchObject({ success: true, limit: 10, remaining: 4 })
  await vi.waitFor(() => expect(upstash.used.analytics).toBe(20))
  expect(upstash.used).toMatchObject({ login: 8, research: 12, blocked: 2, reset: 1 })
  upstash.check()
})

it('refuses other commands, scripts, clients and tokens', async () => {
  const { UPSTASH_REDIS_REST_URL: url, UPSTASH_REDIS_REST_TOKEN: token } = upstash.env
  const redis = new Redis({ url, token })
  await expect(redis.get('abundance:login')).rejects.toThrow('refused')
  await expect(redis.eval('return 1', [], [])).rejects.toThrow('refused')
  await expect(limits.checkRateLimit('login', 'plain address')).rejects.toThrow('refused')
  await expect(new Redis({ url, token: 'wrong' }).get('x')).rejects.toThrow('refused')
  expect(() => upstash.check()).toThrow('refused calls')
})

it('does not count as used without a call', () => {
  expect(() => upstash.check()).toThrow('did not use')
})
