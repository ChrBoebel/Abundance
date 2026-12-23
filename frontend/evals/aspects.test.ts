/** A title-coverage check. English and German aspect lists never enter the search code. */
import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import { researchCatalog } from '../lib/deepsearch'
import { initial, search, type Paper } from '../lib/scholar'
import fixture from './two-aspects.json'
import recorded from './reading-list.json'

type Question = (typeof fixture.items)[number]
type Measures = { ids: string[]; titles: string[]; hits: number[] }
type RecordRow = { id: string; english: string; direct: Measures; translated: Measures; reading: Measures }
type Labels = Pick<Question, 'a' | 'b'>
const k = fixture.metric.k
const digest = '50061f834f1fb863e94a6b30ad05bdbc9ca4bab190c2ec6eff0233ab74586118'

function normalize(text: string) {
  return text
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}

function score({ a, b }: Labels, titles: string[]) {
  const seen = new Set<string>()
  const patterns = [a, b].map((aspect) => [...aspect.en, ...aspect.de].map(normalize))
  const hits: number[] = []
  for (const [rank, value] of titles.slice(0, k).entries()) {
    const title = normalize(value)
    if (!title || seen.has(title)) continue
    seen.add(title)
    if (patterns.every((parts) => parts.some((part) => title.includes(part)))) hits.push(rank + 1)
  }
  return hits
}

describe('frozen two-aspect title coverage', () => {
  it('pins all questions, aspect lists and the scoring rules before retrieval', () => {
    const bytes = readFileSync(new URL('./two-aspects.json', import.meta.url), 'utf8').replaceAll(
      '\r\n',
      '\n',
    )
    expect(createHash('sha256').update(bytes).digest('hex')).toBe(digest)
    expect(k).toBe(5)
    expect(fixture.items).toHaveLength(24)
    expect(new Set(fixture.items.map((q) => q.id)).size).toBe(24)
    for (const { a, b } of fixture.items)
      for (const list of [a.de, a.en, b.de, b.en]) {
        expect(list.length).toBeGreaterThan(0)
        for (const word of list) expect(normalize(word)).toBeTruthy()
      }
  })
  it('recomputes the reported totals from frozen titles without contacting a server', () => {
    expect(recorded.digest).toBe(digest)
    expect(recorded.rows).toHaveLength(fixture.items.length)
    expect(recorded.slots).toBe(fixture.items.length * k)
    for (const method of ['direct', 'translated', 'reading'] as const) {
      let titles = 0,
        questions = 0
      for (const [i, row] of recorded.rows.entries()) {
        const label = fixture.items[i]
        expect(row.id).toBe(label.id)
        const list = row[method]
        expect(list.titles).toHaveLength(k)
        expect(new Set(list.ids).size).toBe(k)
        const hits = score(label, list.titles)
        expect(list.hits).toEqual(hits)
        titles += hits.length
        if (hits.length) questions++
      }
      expect(recorded[method]).toEqual({ titles, questions })
    }
  })
  it('counts both aspects in one title and never backfills missing or duplicate ranks', () => {
    const labels = {
      a: { label: 'Wälder', en: ['forest'], de: ['wald'] },
      b: { label: 'Straßen', en: ['road'], de: ['straß'] },
    }
    const titles = [
      '  WÁLD + Straße!',
      'Wald Strasse',
      'Forest',
      'roads',
      'Roads in forests',
      'Straßen am Wald',
    ]
    expect(score(labels, titles)).toEqual([1, 5])
    expect(score(labels, ['Roads', 'forest'])).toEqual([])
    expect(score(labels, ['Forest roads'])).toEqual([1])
  })
})

// Opt in to the local Next.js catalog. No network activity in ordinary tests.
if (process.env.ASPECT_CATALOG_PORT) {
  it('compares the reading list with the original German semantic query', async () => {
    const port = Number(process.env.ASPECT_CATALOG_PORT)
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error('Invalid local port')
    const get = globalThis.fetch
    const base = 'http://127.0.0.1:' + port
    vi.stubGlobal('fetch', (path: string, init?: RequestInit) => {
      if (!path.startsWith('/api/scholar?')) throw Error('Unexpected non-catalog request')
      return get(base + path, { ...init, redirect: 'error' })
    })
    try {
      const rows: RecordRow[] = []
      const signal = AbortSignal.timeout(240000)
      for (const label of fixture.items) {
        const { id, question } = label
        const direct = await search({ ...initial, method: 'semantic', q: question }, 0, signal)
        const result = await researchCatalog(question, signal, () => {})
        expect(direct.method).toBe('semantic')
        expect(result.preview).toBe(false)
        expect(result.size).toBe(603095)
        expect(result.size).toBe(direct.size)
        expect(result.searches).toHaveLength(3)
        expect(result.limitations.join()).not.toContain('teilweise')
        function measure(works: Paper[]) {
          const titles = works.slice(0, k).map(({ title }) => title)
          return { ids: works.slice(0, k).map((p) => p.id), titles, hits: score(label, titles) }
        }
        const english = result.searches.find((s) => s.translated)?.query
        if (!english) throw Error('Missing local translation for ' + id)
        const translated = await search({ ...initial, method: 'semantic', q: english }, 0, signal)
        expect(translated.method).toBe('semantic')
        expect(translated.size).toBe(result.size)
        rows.push({
          id,
          english,
          direct: measure(direct.items),
          translated: measure(translated.items),
          reading: measure(result.papers),
        })
      }
      const totals = (method: 'direct' | 'translated' | 'reading') => ({
        titles: rows.reduce((n, r) => n + r[method].hits.length, 0),
        questions: rows.filter((r) => r[method].hits.length).length,
      })
      // Score the final combined list on the separate known-work task too.
      const cases: { query: string; targets: string[] }[] = JSON.parse(
        readFileSync(new URL('../../backend/evals/scholar_de.json', import.meta.url), 'utf8'),
      )
      expect(cases).toHaveLength(26)
      const known = []
      for (const { query, targets } of cases) {
        const result = await researchCatalog(query, signal, () => {})
        expect(result.searches).toHaveLength(3)
        expect(result.size).toBe(603095)
        expect(result.limitations.join()).not.toContain('teilweise')
        const top = result.papers.slice(0, k).map((p) => p.id)
        known.push({ top, hits: top.filter((id) => targets.includes(id)) })
      }
      const knownHits = known.filter((row) => row.hits.length).length
      const report = {
        digest,
        questions: rows.length,
        slots: rows.length * k,
        direct: totals('direct'),
        translated: totals('translated'),
        reading: totals('reading'),
        rows,
        knownHits,
        known,
      }
      if (process.env.ASPECT_OUTPUT)
        writeFileSync(process.env.ASPECT_OUTPUT, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
      console.log({
        direct: report.direct,
        translated: report.translated,
        reading: report.reading,
        knownHits,
      })
    } finally {
      vi.unstubAllGlobals()
    }
  }, 250000)
}
