import { describe, expect, it, vi } from 'vitest'
import {
  exampleQuestions,
  planReading,
  selectPapers,
  traceLinks,
  researchCatalog,
  readingPapers,
  readingMarkdown,
  type ReadingSources,
} from './deepsearch'
import { previewMatcher } from './scholar-preview'
import type { CatalogStats, Paper } from './scholar'
import sample from './sample.json'

const stats: CatalogStats = {
  preview: false,
  semanticAvailable: true,
  size: 50,
  withDoi: 40,
  links: 10,
  fields: {},
  years: {},
  openAccess: 4,
}
const fallback = { ...stats, preview: true, semanticAvailable: false, size: sample.length }
const step = { method: 'hybrid' as const, query: 'urban studies', found: 3 }
function paper(n: number): Paper {
  return {
    ...sample[0],
    id: 'W' + n,
    doi: '10.1234/abc' + n,
    title: 'Titel ' + n,
    year: 2020 + n,
    references: [],
  }
}
const [a, b, c, d] = [1, 2, 3, 4].map(paper)
function source(): ReadingSources {
  return {
    stats: async () => stats,
    retrieve: async ({ method }) => ({ method, size: 50, items: [a, b, c, d], total: 42, fields: [] }),
    detail: async (p) => ({
      paper: p,
      references: p.id === b.id ? [a] : [],
      citedBy: p.id === a.id ? [b] : [],
      related: [d],
    }),
  }
}
const signal = new AbortController().signal

describe('DeepSearch planning and ranking', () => {
  it('uses the original query for multilingual retrieval and discloses topic aliases', () => {
    const plan = planReading('Wie beeinflusst KI den Arbeitsmarkt?', stats)
    expect(plan).toHaveLength(3)
    expect(plan[0]).toEqual({ method: 'semantic', query: 'Wie beeinflusst KI den Arbeitsmarkt?' })
    expect(plan[1].query).toContain('labor market')
    expect(planReading('Was ist Neuroplastizität?', fallback)[0].query).toBe('neuroplasticity')
    expect(planReading(exampleQuestions[0], fallback)).toHaveLength(1)
    expect(planReading('Mensch und Tier', fallback)).toEqual([{ query: 'mensch tier', method: 'hybrid' }])
  })
  it('preserves identifiers and exact phrases, caps token counts and rejects invalid input', () => {
    for (const q of ['10.1234/Something%28%29', 'W348', 'https://doi.org/10.1234/abc', '„rise of the sea“']) {
      expect(planReading(q, stats)).toEqual([{ method: 'lexical', query: q }])
    }
    const long = Array.from({ length: 28 }, (_, i) => 'word' + i).join(' ')
    expect(planReading(long, stats)[1].query.split(' ')).toHaveLength(16)
    for (const input of ['?!?', 'A', 'a'.repeat(257), '"' + 'and '.repeat(17) + '"'])
      expect(() => planReading(input, stats)).toThrow()
    expect(() => planReading('und zu', fallback)).toThrow()
    expect(() => planReading('und zu', stats)).toThrow()
  })
  it('translates German text only on a compatible catalog and keeps the original query', () => {
    const mt = { ...stats, translationAvailable: true }
    const q = 'Wie helfen Pflanzen gegen Hitze?'
    const plan = planReading(q, mt)
    expect(plan).toHaveLength(3)
    expect(plan[0]).toEqual({ method: 'semantic', query: q })
    expect(plan[1]).toEqual({ method: 'semantic', query: q, translate: 'de-en' })
    for (const input of [
      'How do plants affect air quality?',
      'What was the impact of air quality?',
      '10.1234/über',
      'W123',
      '„Was ist Bildung?“',
    ])
      expect(planReading(input, mt).some((s) => s.translate)).toBe(false)
    expect(planReading(q, { ...mt, semanticAvailable: false }).some((s) => s.translate)).toBe(false)
  })
  it('keeps distinctive names alongside aliases without treating German nouns as abbreviations', () => {
    const plan = planReading('Wie beeinflusst die Nutzung von ChatGPT den Lernerfolg an Hochschulen?', stats)
    expect(plan[1].query).toBe('chatgpt higher education learning outcomes')
    expect(planReading('Senkt Solarenergie CO2?', stats)[1].query).toBe('co2 solar')
    expect(planReading('Welche Rolle spielt KI in der Bildung?', stats)[1].query).toBe(
      'artificial intelligence education',
    )
    expect(planReading('Impact', stats)[0].query).toBe('Impact')
  })
  it('does not count the same semantic query twice if translation left it unchanged', () => {
    const semantic = { ...step, method: 'semantic' as const }
    const translated = { ...semantic, translated: true }
    // At rank two, a scores 2/12 behind b's 2/11. Including the
    // duplicate original would put a ahead of b with 3/12.
    const groups = [
      { step: semantic, items: [c, a] },
      { step: translated, items: [c, a] },
      { step, items: [b] },
      { step: { ...step, method: 'lexical' as const }, items: [b] },
    ]
    expect(selectPapers(groups).papers.map((p) => p.id)).toEqual(['W3', 'W2', 'W1'])
  })
  it('ranks a shared topic above a much broader subject, regardless of API ordering', () => {
    const generic = { ...a, title: 'What determines productivity?' }
    const combined = { ...b, title: 'How remote work affects productivity' }
    const data = selectPapers(
      [
        { step: { ...step, method: 'semantic' }, items: [generic] },
        { step, items: [generic, combined] },
        { step: { ...step, method: 'lexical' }, items: [combined] },
      ],
      'Beeinflusst Homeoffice die Produktivität?',
    )
    expect(data.papers.map((p) => p.id)).toEqual([b.id, a.id])
  })
  it('deduplicates within each ranking by DOI, excludes withdrawn and malformed hits, and fuses repeated works', () => {
    const result = selectPapers([
      { step, items: [a, { ...a, id: 'W77' }, b, c, { ...d, title: 'WITHDRAWN: Work' }] },
      { step: { ...step, method: 'semantic' }, items: [b, { ...d, url: 'javascript:abc' }] },
    ])
    expect(result.candidates).toBe(3)
    expect(result.papers.map((p) => p.id)).toEqual(['W2', 'W1', 'W3'])
  })
  it('keeps real edge direction and excludes self links, duplicate edges and unrelated recommendations', () => {
    expect(
      traceLinks(
        [a, b],
        [
          { paper: a, references: [a], citedBy: [b], related: [c] },
          { paper: b, references: [a], citedBy: [], related: [d] },
          { paper: d, references: [a], citedBy: [b], related: [] },
        ],
      ),
    ).toEqual([{ from: b, to: a }])
  })
  it('recovers a selected pair even when both sets of forty neighbors miss their edge', () => {
    const seed = { ...a, references: [a.id, b.id, b.id, 'W123456'] }
    const neighbors = Array.from({ length: 40 }, (_, i) => paper(i + 100))
    const details = [
      { paper: seed, references: neighbors, citedBy: [], related: [c] },
      { paper: b, references: [], citedBy: neighbors, related: [] },
    ]
    const links = traceLinks([a, b, c], details)
    expect(links[0]).toEqual({ from: a, to: b })
    expect(links.filter((edge) => edge.from.id === a.id && edge.to.id === b.id)).toHaveLength(1)
    expect(links.length).toBeLessThanOrEqual(4)
    expect(links.some((edge) => edge.to.id === c.id)).toBe(false)
  })
  it('can confirm a page citation without requesting details for every selected paper', () => {
    const from = { ...d, links: [b.id, d.id, b.id, 'W77'] }
    expect(traceLinks([a, b, c, from], [])).toEqual([{ from, to: b }])
    expect(traceLinks([from, { ...b, title: '[RETRACTED] Study' }], [])).toEqual([])
  })
})

describe('catalog workflow', () => {
  it('retains the recorded direction and flags a citation to a later publication year', async () => {
    const api = source()
    const data = await researchCatalog('W10001 W10002', signal, vi.fn(), {
      ...api,
      detail: async (p) => ({
        paper: p.id === a.id ? { ...p, references: [b.id] } : p,
        references: [],
        citedBy: [],
        related: [],
      }),
    })
    expect(data.links).toEqual([{ from: a, to: b }])
    expect(readingMarkdown(data)).toContain('späteres Erscheinungsjahr')
    const ordinary = await researchCatalog('W10001 W10002', signal, vi.fn(), api)
    expect(readingMarkdown(ordinary)).not.toContain('späteres Erscheinungsjahr')
  })
  it('executes at most three searches and three graph queries, preserving separate denominators', async () => {
    const api = source()
    const retrieve = vi.fn(api.retrieve)
    const detail = vi.fn(api.detail)
    const progress = vi.fn()
    const data = await researchCatalog('Wie beeinflusst KI den Arbeitsmarkt?', signal, progress, {
      ...api,
      retrieve,
      detail,
    })
    expect(progress.mock.calls.flat()).toEqual(['plan', 'retrieve', 'cite', 'review'])
    expect(retrieve).toHaveBeenCalledTimes(3)
    expect(detail).toHaveBeenCalledTimes(3)
    expect(data.candidates).toBe(4)
    expect(data.searches[0].found).toBe(42)
    expect(data.links).toHaveLength(1)
    expect(data.summary).toContain('2021–2024')
    expect(data.limitations.join()).toContain('widersprechen')
  })
  it('records the actual English text and rejects an unreported translation pass', async () => {
    const api = source()
    const english = 'What do we know about oceans?'
    const read = (translation?: string) =>
      researchCatalog('Was wissen wir über Ozeane?', signal, vi.fn(), {
        ...api,
        stats: async () => ({ ...stats, translationAvailable: true }),
        retrieve: async (s, signal) => ({
          ...(await api.retrieve(s, signal)),
          ...(s.translate ? { translatedQuery: translation } : {}),
        }),
      })
    const ok = await read(english)
    expect(ok.searches.filter((s) => s.translated)).toEqual([
      { query: english, method: 'semantic', found: 42, translated: true },
    ])
    expect(ok.limitations.join()).toContain('lokal übersetzt')
    expect(readingMarkdown(ok)).toContain('semantic (lokal übersetzt) · ' + english)
    const partial = await read()
    expect(partial.searches).toHaveLength(2)
    expect(partial.limitations.join()).toContain('ausgefallen')
    expect(partial.limitations.join()).not.toContain('lokal übersetzt')
  })
  it('spends the last slot on translated keywords, falling back when no useful translation arrives', async () => {
    const api = source()
    const q = 'Wie beeinflusst ChatGPT den Lernerfolg?'
    const read = async (translatedQuery?: string) => {
      const retrieve = vi.fn<ReadingSources['retrieve']>(async (s, signal) => ({
        ...(await api.retrieve(s, signal)),
        ...(s.translate ? { translatedQuery } : {}),
      }))
      const result = await researchCatalog(q, signal, vi.fn(), {
        ...api,
        stats: async () => ({ ...stats, translationAvailable: true }),
        retrieve,
      })
      expect(retrieve).toHaveBeenCalledTimes(3)
      const final = retrieve.mock.calls[2][0]
      expect(result.searches.at(-1)).toMatchObject(final)
      return final
    }
    expect(await read('How does it affect student achievement?')).toEqual({
      method: 'hybrid',
      query: 'chatgpt student achievement',
    })
    for (const value of [undefined, 'How does it?', '']) {
      expect(await read(value)).toEqual({ method: 'hybrid', query: 'chatgpt learning outcomes' })
    }
    const long = Array.from({ length: 24 }, (_, i) => 'term' + i).join(' ')
    expect((await read(long)).query.split(' ')).toHaveLength(16)
  })
  it('does not silently mix a server result and a browser fallback, and preserves useful partial work', async () => {
    const api = source()
    const result = await researchCatalog(exampleQuestions[0], signal, vi.fn(), {
      ...api,
      retrieve: async (s, signal) =>
        s.method === 'semantic'
          ? { method: 'sample', items: [paper(7)], total: 1, size: sample.length, fields: [] }
          : api.retrieve(s, signal),
      detail: async () => {
        throw Error('down')
      },
    })
    expect(result.links).toHaveLength(0)
    expect(result.papers.some((p) => p.id === 'W7')).toBe(false)
    expect(result.limitations.join()).toContain('ausgefallen')
    expect(result.limitations.join()).toContain('teilweise')
  })
  it('requires an admitted result and distinguishes unavailable and empty catalogs', async () => {
    const api = source()
    const action = (retrieve: ReadingSources['retrieve']) =>
      researchCatalog('test', signal, vi.fn(), { ...api, retrieve })
    await expect(
      action(async () => {
        throw Error('private upstream text')
      }),
    ).rejects.toThrow('nicht verfügbar')
    await expect(
      action(async ({ method }) => ({ method, items: [], total: 0, size: 50, fields: [] })),
    ).rejects.toThrow('Keine passenden')
  })
  it('never sends another wave or builds a result after cancellation', async () => {
    const abort = new AbortController()
    const api = source()
    const detail = vi.fn(api.detail)
    const retrieve = vi.fn<ReadingSources['retrieve']>(async (s, signal) => {
      abort.abort()
      return api.retrieve(s, signal)
    })
    await expect(
      researchCatalog('Deep learning', abort.signal, vi.fn(), { ...api, retrieve, detail }),
    ).rejects.toMatchObject({ name: 'AbortError' })
    expect(retrieve.mock.calls.length).toBeLessThanOrEqual(2)
    expect(detail).not.toHaveBeenCalled()
  })
  it('exports directed citations, only one bibliography entry per work and escaped headings', async () => {
    const api = source()
    const data = await researchCatalog('[Study](url)\n# Heading', signal, vi.fn(), api)
    data.links.push({ from: d, to: paper(5) })
    expect(readingPapers(data)).toHaveLength(5)
    expect(readingMarkdown(data)).toContain('[2] zitiert [1]')
    expect(readingMarkdown(data)).toContain('[4] zitiert [5]')
    expect(readingMarkdown(data)).not.toContain('\n# Heading')
  })
  it.each(exampleQuestions)(
    'finds a useful start in the actual 1,008-work sample for %s',
    async (question) => {
      const data = await researchCatalog(question, signal, vi.fn(), {
        stats: async () => fallback,
        retrieve: async (step) => {
          const items = sample.filter(previewMatcher(step.query))
          return { method: 'sample', size: sample.length, items, total: items.length, fields: [] }
        },
        detail: async (p) => ({
          paper: p,
          preview: true,
          related: [],
          references: sample.filter((w) => (p.references as string[]).includes(w.id)),
          citedBy: sample.filter((w) => (w.references as string[]).includes(p.id)),
        }),
      })
      expect(data.preview).toBe(true)
      expect(data.papers.length).toBeGreaterThan(0)
      expect(data.links.length).toBeGreaterThan(0)
    },
  )
})
