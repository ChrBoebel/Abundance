/** A title-coverage check. English and German aspect lists never enter the search code. */
import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import { planReading, researchCatalog } from '../lib/lesepfad'
import { initial, search, type Paper, type Result } from '../lib/scholar'
import fixture from './two-aspects.json'
import heldOut from './held-out.json'

type Question = (typeof fixture.items)[number]
type Measures = { ids: string[]; titles: string[]; hits: number[] }
type RecordRow = { id: string; english: string; direct: Measures; translated: Measures; reading: Measures }
type Known = { top: string[]; hits: string[] }
type Report = {
  digest: string
  slots: number
  questions: number
  rows: RecordRow[]
  direct: Totals
  translated: Totals
  reading: Totals
  knownHits?: number
  known?: Known[]
  skippedTranslation?: string[]
}
type Totals = { titles: number; questions: number }
const knownCases: { query: string; targets: string[] }[] = JSON.parse(
  readFileSync(new URL('../../backend/evals/scholar_de.json', import.meta.url), 'utf8'),
)
type Labels = Pick<Question, 'a' | 'b'>
const k = fixture.metric.k
const read = (name: string): Report => JSON.parse(readFileSync(new URL('./' + name, import.meta.url), 'utf8'))
const transfer = {
  items: heldOut.items,
  input: 'held-out.json',
  digest: 'dfb1d6784d2025d04ad66e15f7de57240874e26a905300db40b89bd0a939dfb6',
  count: 52,
} as const
const suites = [
  {
    label: 'development',
    items: fixture.items,
    input: 'two-aspects.json',
    output: 'reading-list.json',
    digest: '50061f834f1fb863e94a6b30ad05bdbc9ca4bab190c2ec6eff0233ab74586118',
    count: 24,
    size: 603095,
    timeout: 240000,
    port: process.env.ASPECT_CATALOG_PORT,
    save: process.env.ASPECT_OUTPUT,
  },
  {
    ...transfer,
    label: 'transfer',
    output: 'held-out-results.json',
    size: 603095,
    timeout: 240000,
    port: process.env.HELD_OUT_CATALOG_PORT,
    save: process.env.HELD_OUT_OUTPUT,
  },
  {
    ...transfer,
    label: 'transfer, atlas',
    output: 'atlas-held-out-results.json',
    size: 6808154,
    timeout: 1800000,
    port: process.env.HELD_OUT_ATLAS_PORT,
    save: process.env.HELD_OUT_ATLAS_OUTPUT,
  },
] as const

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

function totals(rows: RecordRow[], method: 'direct' | 'translated' | 'reading'): Totals {
  return {
    titles: rows.reduce((n, r) => n + r[method].hits.length, 0),
    questions: rows.filter((r) => r[method].hits.length).length,
  }
}

function skipped(items: readonly Question[]) {
  return items
    .filter(
      ({ question }) =>
        !planReading(question, {
          semanticAvailable: true,
          translationAvailable: true,
        }).some((s) => s.translate),
    )
    .map((item) => item.id)
}

/** Both catalogs must answer the same English questions, or their results are not comparable. */
function expectSameTranslations(rows: RecordRow[]) {
  const english = (list: RecordRow[]) => list.map((row) => [row.id, row.english])
  expect(english(rows)).toEqual(english(read('held-out-results.json').rows))
}

describe.each(suites)(
  'two-aspect coverage ($label)',
  ({ items, input, output, digest, count, size, timeout, label, port, save }) => {
    it('pins the questions and scoring labels before retrieval', () => {
      const bytes = readFileSync(new URL('./' + input, import.meta.url), 'utf8').replaceAll('\r\n', '\n')
      expect(createHash('sha256').update(bytes).digest('hex')).toBe(digest)
      expect(k).toBe(5)
      expect(heldOut.metric.k).toBe(k)
      expect(items).toHaveLength(count)
      expect(new Set(items.map((q) => q.id)).size).toBe(count)
      expect(new Set(items.map((q) => q.question)).size).toBe(count)
      for (const { a, b } of items)
        for (const list of [a.de, a.en, b.de, b.en]) {
          expect(list.length).toBeGreaterThan(0)
          for (const word of list) expect(normalize(word)).toBeTruthy()
        }
      if (label !== 'development') {
        const fields = new Set(items.map((q) => q.field))
        expect(fields.size).toBe(26)
        for (const field of fields) expect(items.filter((q) => q.field === field)).toHaveLength(2)
      }
    })
    it('recomputes the reported totals from frozen titles without contacting a server', () => {
      const recorded = read(output)
      expect(recorded.digest).toBe(digest)
      expect(recorded.rows).toHaveLength(count)
      expect(recorded.questions).toBe(count)
      expect(recorded.slots).toBe(count * k)
      expect(recorded.skippedTranslation ?? []).toEqual(skipped(items))
      for (const method of ['direct', 'translated', 'reading'] as const) {
        for (const [i, row] of recorded.rows.entries()) {
          const item = items[i]
          expect(row.id).toBe(item.id)
          expect(row.english.trim()).toBeTruthy()
          const list = row[method]
          expect(list.titles.length).toBeLessThanOrEqual(k)
          expect(list.ids).toHaveLength(list.titles.length)
          expect(new Set(list.ids).size).toBe(list.ids.length)
          expect(list.hits).toEqual(score(item, list.titles))
        }
        expect(recorded[method]).toEqual(totals(recorded.rows, method))
      }
      if (label === 'transfer, atlas') expectSameTranslations(recorded.rows)
      if (label === 'development') {
        expect(recorded.known).toHaveLength(knownCases.length)
        for (const [index, row] of recorded.known!.entries()) {
          expect(row.top).toHaveLength(k)
          expect(row.hits).toEqual(row.top.filter((id) => knownCases[index].targets.includes(id)))
        }
        expect(recorded.knownHits).toBe(recorded.known!.filter((r) => r.hits.length).length)
      }
    })
    // All comparisons require an explicit loopback port. Even the live
    // harness has no network path to a provider, crossref.org or a DOI.
    if (!port) return
    it('compares local semantic search and the actual reading list', async () => {
      if (!/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535) throw Error('Invalid local port')
      const get = globalThis.fetch
      vi.stubGlobal('fetch', async (path: string, init?: RequestInit) => {
        if (!path.startsWith('/api/scholar?')) throw Error('Unexpected non-catalog request')
        const response = await get('http://127.0.0.1:' + port + path, { ...init, redirect: 'error' })
        if (!response.ok) console.warn('Local catalog', response.status, path)
        return response
      })
      try {
        const rows: RecordRow[] = []
        const signal = AbortSignal.timeout(timeout)
        const skippedTranslation: string[] = []
        async function readingList(question: string) {
          const result = await researchCatalog(question, signal, () => {})
          expect(result.preview).toBe(false)
          expect(result.size).toBe(size)
          expect(result.searches, question + ' ' + JSON.stringify(result.searches)).toHaveLength(3)
          expect(result.limitations.join()).not.toMatch(/teilweise|ausgefallen/)
          return result
        }
        for (const item of items) {
          const { id, question } = item
          const direct = await search({ ...initial, method: 'semantic', q: question }, 0, signal)
          const result = await readingList(question)
          expect(direct.method).toBe('semantic')
          expect(result.size).toBe(direct.size)
          function measure(works: Paper[]) {
            const titles = works.slice(0, k).map(({ title }) => title)
            return { ids: works.slice(0, k).map((p) => p.id), titles, hits: score(item, titles) }
          }
          let english = result.searches.find((s) => s.translated)?.query
          if (!english) {
            // A missed language hint must not remove this question from the
            // benchmark or inject the baseline translation into the planner.
            skippedTranslation.push(id)
            const args = new URLSearchParams({ q: question, method: 'semantic', translate: 'de-en' })
            const response = await fetch('/api/scholar?' + args, { signal })
            if (!response.ok) throw Error('Could not translate comparison question ' + id)
            english = ((await response.json()) as Result).translatedQuery
          }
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
        expect(skippedTranslation).toEqual(skipped(items))
        if (label === 'transfer, atlas') expectSameTranslations(rows)
        const report: Report = {
          digest,
          questions: rows.length,
          slots: rows.length * k,
          direct: totals(rows, 'direct'),
          translated: totals(rows, 'translated'),
          reading: totals(rows, 'reading'),
          rows,
        }
        if (label === 'development') {
          expect(knownCases).toHaveLength(26)
          const known = []
          for (const { query, targets } of knownCases) {
            const result = await readingList(query)
            const top = result.papers.slice(0, k).map((p) => p.id)
            known.push({ top, hits: top.filter((id) => targets.includes(id)) })
          }
          report.knownHits = known.filter((row) => row.hits.length).length
          report.known = known
        } else {
          report.skippedTranslation = skippedTranslation
        }
        if (save) writeFileSync(save, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
        console.log({
          direct: report.direct,
          translated: report.translated,
          reading: report.reading,
          skippedTranslation,
          knownHits: report.knownHits,
        })
      } finally {
        vi.unstubAllGlobals()
      }
    }, timeout + 10000)
  },
)
