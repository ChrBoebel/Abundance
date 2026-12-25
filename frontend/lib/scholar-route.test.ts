import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GET } from '../app/api/scholar/route'
import { exampleQuestions, researchCatalog } from './lesepfad'
import sample from './sample.json'

const backend = vi.hoisted(() => vi.fn())
// The real module only loads inside the Next.js server.
vi.mock('./backend', () => ({ backendRequest: backend }))

const ask = (query: string) => GET(new Request('https://example.org/api/scholar?' + query))
const seed = sample.find((work) => work.references.length > 0)!

beforeEach(() => {
  backend.mockReset().mockRejectedValue(Error('offline'))
  vi.stubEnv('RESEARCH_BACKEND_URL', '')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('asks the catalog for similar works unless a request leaves them out', async () => {
  const detail = { paper: seed, references: [], citedBy: [] }
  backend.mockImplementation(async () => Response.json(detail))
  await ask('id=' + seed.id)
  expect(await (await ask('id=' + seed.id + '&related=0')).json()).toEqual(detail)
  expect(backend.mock.calls.map(([path]) => path)).toEqual([
    '/api/v1/scholar/paper?id=' + seed.id,
    '/api/v1/scholar/paper?id=' + seed.id + '&related=false',
  ])
})

it('rejects the option with another value or outside a detail', async () => {
  for (const query of ['id=W1&related=1', 'id=W1&related=', 'q=x&related=0', 'stats=1&related=0', 'id=W1&stats=1&related=0'])
    expect((await ask(query)).status).toBe(400)
  expect(backend).not.toHaveBeenCalled()
})

it('leaves out similar works in the preview and changes nothing else', async () => {
  const { related, ...rest } = await (await ask('id=' + seed.id)).json()
  expect(related.length).toBeGreaterThan(0)
  expect(await (await ask('id=' + seed.id + '&related=0')).json()).toEqual(rest)
})

it('builds the same reading path without similar works', async () => {
  const requests: string[] = []
  // A server that ignores the option still sends them.
  const read = async (ignored: boolean) => {
    vi.stubGlobal('fetch', async (url: string) => {
      requests.push(url)
      return ask(url.split('?')[1].replace(ignored ? '&related=0' : /$/, ''))
    })
    const result = await researchCatalog(exampleQuestions[0], new AbortController().signal, vi.fn())
    return { ...result, elapsedMs: 0 }
  }
  const path = await read(false)
  expect(path.links.length).toBeGreaterThan(0)
  expect(await read(true)).toEqual(path)
  const details = requests.filter((url) => url.includes('id='))
  expect(details).toHaveLength(6)
  expect(details.every((url) => /\?id=W\d+&related=0$/.test(url))).toBe(true)
})

const kinds = { stats: 'stats=1', search: 'q=deep+learning', semantic: 'q=deep+learning&method=semantic', detail: 'id=' + seed.id }
const size = 6808154
const stats = {
  size, fields: { Medicine: size }, years: { 2019: size }, openAccess: 20, links: 1, withDoi: 30, semanticAvailable: false,
}
const outages: [string, () => Promise<Response>][] = [
  ['timeout', () => Promise.reject(new DOMException('PRIVATE timeout', 'TimeoutError'))],
  ['network error', () => Promise.reject(new TypeError('PRIVATE host'))],
  ['server error', async () => new Response('PRIVATE trace', { status: 500 })],
  ['overload', async () => new Response('PRIVATE queue', { status: 503 })],
  ['refused access', async () => new Response('PRIVATE', { status: 401 })],
  ['other text', async () => new Response('<h1>PRIVATE</h1>')],
  ['cut off answer', async () => new Response('{"size":6808154,"items":[')],
  ['no object', async () => Response.json(null)],
  ['list', async () => Response.json([])],
  ['missing fields', async () => Response.json({ error: 'PRIVATE' })],
  ['damaged fields', async () => Response.json({ size: '6808154', total: -1, fields: [], items: {}, paper: null, references: [], citedBy: [] })],
  ['damaged work', async () => Response.json({ size: 1, total: 1, items: [null], paper: seed, references: [null], citedBy: [] })],
]

describe('configured catalog', () => {
  beforeEach(() => vi.stubEnv('RESEARCH_BACKEND_URL', 'http://catalog.invalid'))

  it.each(outages)('never switches to the sample after: %s', async (_, answer) => {
    backend.mockImplementation(answer)
    for (const query of Object.values(kinds)) {
      const response = await ask(query)
      expect([query, response.status, await response.text()]).toEqual([query, 503, ''])
    }
    expect(backend).toHaveBeenCalledTimes(4)
  })

  it('keeps the known error codes', async () => {
    for (const status of [400, 422, 429]) {
      backend.mockImplementation(async () => new Response('PRIVATE', { status }))
      for (const query of Object.values(kinds)) {
        const response = await ask(query)
        expect([response.status, await response.text()]).toEqual([status, ''])
      }
    }
    backend.mockImplementation(async () => new Response(null, { status: 404 }))
    expect((await ask(kinds.detail)).status).toBe(404)
    // Only a work can be missing. A search or the totals without an address are an outage.
    for (const query of [kinds.stats, kinds.search, kinds.semantic])
      expect((await ask(query)).status).toBe(503)
    backend.mockClear()
    expect((await ask('limit=99')).status).toBe(400)
    expect(backend).not.toHaveBeenCalled()
  })

  it('passes on usable answers, also without any match', async () => {
    for (const [query, payload] of [
      [kinds.stats, stats],
      [kinds.search, { items: [], total: 0, size, fields: [], method: 'hybrid' }],
      [kinds.detail, { paper: seed, references: [], citedBy: [], related: [] }],
      [kinds.detail + '&related=0', { paper: seed, references: [], citedBy: [] }],
    ] as const) {
      backend.mockImplementation(async () => Response.json(payload))
      const response = await ask(query)
      expect([response.status, await response.json()]).toEqual([200, payload])
    }
  })

  it('rejects a partial catalog, an unrelated detail or an unusable work, without returning its data', async () => {
    const result = { items: [seed], total: 1, size, fields: [], method: 'hybrid' }
    const detail = { paper: seed, references: [], citedBy: [] }
    for (const [query, payload] of [
      [kinds.stats, { ...stats, years: undefined }],
      [kinds.stats, { ...stats, fields: { Medicine: 'PRIVATE' } }],
      [kinds.search, { ...result, method: 'sample' }],
      [kinds.semantic, result],
      [kinds.search, { ...result, profile: { years: {} } }],
      [kinds.search, { ...result, total: 0 }],
      [kinds.search, { ...result, items: [{ ...seed, authors: 'PRIVATE' }] }],
      [kinds.detail, detail],
      [kinds.detail, { ...detail, related: [], paper: { ...seed, id: 'W0' } }],
      [kinds.detail, { ...detail, related: [{ title: 'PRIVATE' }] }],
      [kinds.detail + '&related=0', { ...detail, citedBy: [{}] }],
    ] as const) {
      backend.mockImplementation(async () => Response.json(payload))
      const response = await ask(query)
      expect([query, response.status, await response.text()]).toEqual([query, 503, ''])
    }
  })

  it('recovers with the next request', async () => {
    expect((await ask(kinds.stats)).status).toBe(503)
    backend.mockImplementation(async () => Response.json(stats))
    expect(await (await ask(kinds.stats)).json()).toEqual(stats)
  })

  it('drops only the failed run from a reading path instead of ending it', async () => {
    const works = sample.slice(0, 3)
    backend.mockImplementation(async (path: string) => {
      if (path.endsWith('/stats')) return Response.json(stats)
      if (path.includes('/paper?')) return Response.json({ paper: works.find(({ id }) => path.includes(id)), references: [], citedBy: [] })
      const method = new URLSearchParams(path.split('?')[1]).get('method')
      if (method === 'hybrid') throw new DOMException('slow', 'TimeoutError')
      return Response.json({ items: works, total: 3, size, fields: [], method })
    })
    vi.stubGlobal('fetch', (url: string) => ask(url.split('?')[1]))
    const result = await researchCatalog(exampleQuestions[0], new AbortController().signal, vi.fn())
    expect(result).toMatchObject({ size, preview: false, searches: [{ method: 'lexical' }] })
    expect(result.papers).toHaveLength(3)
    expect(result.limitations.join()).toContain('Suchläufe ist ausgefallen')
  })
})

it('keeps the labeled sample if no catalog is configured', async () => {
  for (const [, answer] of outages.slice(0, 7)) {
    backend.mockImplementation(answer)
    expect(await (await ask(kinds.stats)).json()).toMatchObject({ size: sample.length, preview: true })
    expect(await (await ask(kinds.search)).json()).toMatchObject({ size: sample.length, method: 'sample' })
    expect(await (await ask(kinds.detail)).json()).toMatchObject({ paper: { id: seed.id }, preview: true })
    expect((await ask(kinds.semantic)).status).toBe(503)
  }
})
