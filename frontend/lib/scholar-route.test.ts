import { afterEach, beforeEach, expect, it, vi } from 'vitest'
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
})
afterEach(() => vi.unstubAllGlobals())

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
