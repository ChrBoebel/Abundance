/**
 * Local stand-in for the Upstash REST calls behind lib/rate-limit.ts, for production builds under test.
 * It knows the two scripts of a sliding window limit in @upstash/ratelimit 2.2 and the counter for its analytics.
 * Everything else is refused and makes check() throw. Never point it at real credentials: it creates its own token.
 */
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { createServer } from 'node:http'

// The SDK names its Lua scripts by hash. A changed script has another hash and is refused here.
const LIMIT = '74740bb3d7792848093cdef586b6b6037c455fd6'
const RESET = '54bd274ddc59fb3be0f42deee2f64322a10e2b50'
const client = /^abundance:(login|research):[0-9a-f]{64}:/
const positive = (value) => Number.isSafeInteger(value) && value > 0

export async function startUpstash() {
  const token = randomBytes(32).toString('hex')
  const counts = new Map()
  const used = { login: 0, research: 0, blocked: 0, reset: 0, analytics: 0 }
  const refused = []

  /** The same decision as slidingWindowLimitScript. Keys carry their window, so a short test needs no expiry. */
  function limit([current, previous, ...values]) {
    const [tokens, now, window, step] = values.map(Number)
    assert(client.test(current) && client.test(previous) && values.length === 4 && step === 1)
    assert([tokens, now, window].every(positive))
    const earlier = Math.floor((1 - (now % window) / window) * (counts.get(previous) ?? 0))
    const count = counts.get(current) ?? 0
    used[current.match(client)[1]]++
    if (earlier + count >= tokens) {
      used.blocked++
      return [-1, tokens]
    }
    counts.set(current, count + 1)
    return [tokens - (count + 1 + earlier), tokens]
  }

  function run(command) {
    const [name, ...args] = command
    const call = String(name).toLowerCase()
    if (call === 'evalsha' && args[0] === LIMIT && Number(args[1]) === 2) return limit(args.slice(2))
    if (call === 'evalsha' && args[0] === RESET && Number(args[1]) === 1) {
      const prefix = String(args[2]).slice(0, -1)
      assert(client.test(prefix) && args[2] === prefix + '*')
      for (const key of counts.keys()) if (key.startsWith(prefix)) counts.delete(key)
      used.reset++
      return null
    }
    if (call === 'zincrby' && /^abundance:(login|research):events:\d+$/.test(args[0]) && Number(args[1]) === 1) {
      return String(++used.analytics)
    }
    throw new Error('Unexpected command')
  }

  function answer(command, encoded) {
    try {
      assert(Array.isArray(command))
      const result = run(command)
      return { result: encoded && typeof result === 'string' ? Buffer.from(result).toString('base64') : result }
    } catch {
      // Only the command name: arguments could identify a client.
      refused.push(String(Array.isArray(command) ? command[0] : 'no command').slice(0, 30))
      return { error: 'ERR refused by the local Upstash fixture' }
    }
  }

  const server = createServer(async (request, response) => {
    const reply = (status, body) =>
      response.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(body))
    try {
      let text = ''
      for await (const part of request) text += part
      if (request.headers.authorization !== 'Bearer ' + token) throw new Error('wrong token')
      if (request.method !== 'POST' || !['/', '/pipeline'].includes(request.url)) throw new Error('wrong endpoint')
      const body = JSON.parse(text)
      const encoded = request.headers['upstash-encoding'] === 'base64'
      if (request.url === '/pipeline') return reply(200, body.map((command) => answer(command, encoded)))
      const result = answer(body, encoded)
      reply(result.error ? 400 : 200, result)
    } catch (error) {
      refused.push(error instanceof SyntaxError || error instanceof TypeError ? 'unreadable request' : error.message)
      reply(400, { error: 'ERR refused by the local Upstash fixture' })
    }
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')

  return {
    env: { UPSTASH_REDIS_REST_URL: `http://127.0.0.1:${server.address().port}`, UPSTASH_REDIS_REST_TOKEN: token },
    used,
    /**
     * The SDK lets every request pass if Redis does not answer in time, and it only warns about failed analytics.
     * A green browser test alone therefore does not prove that the limits were asked.
     */
    check() {
      assert.deepEqual(refused, [], 'The Upstash fixture refused calls')
      assert.ok(used.login > 0 && used.research > 0 && used.reset > 0, 'The app did not use the Upstash fixture')
    },
    async close() {
      server.close()
      server.closeAllConnections()
      await once(server, 'close')
    },
  }
}
