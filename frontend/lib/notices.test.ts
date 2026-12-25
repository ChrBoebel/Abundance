import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '../app/api/scholar/route'
import { exampleReport } from './example-report'
import { getHistory, saveEntry } from './history'
import { readingMarkdown, researchCatalog, selectPapers, traceLinks, type ReadingSources } from './lesepfad'
import {
  excludedFromUnknown,
  excludedText,
  isRetracted,
  noticeCheckFromUnknown,
  noticeCheckText,
  noticeFromUnknown,
  noticeLine,
  noticeText,
} from './notices'
import { cleanMetadata, publicationWarning, withdrawn } from './publication'
import { asMarkdown } from './report'
import { publicReportFromUnknown } from './research-records'
import sample from './sample.json'
import { initial, search, type Paper } from './scholar'
import { restoreLibrary } from './scholar-library'
import { parseResearchEvent } from './sse'
import { PUBLICATION_STATUSES, type NoticeCheck, type PublicationNotice } from './types'

// The real module only loads inside the Next.js server.
vi.mock('./backend', () => ({ backendRequest: () => fetch('https://backend.invalid/') }))

const retracted = {
  status: 'retracted',
  source: 'retraction_watch',
  date: '2024-02-29',
  url: 'https://doi.org/10.1234/notice',
} satisfies PublicationNotice
const possible = { ...retracted, uncertain: true } satisfies PublicationNotice
const corrected = { status: 'corrected', source: 'page' } satisfies PublicationNotice
const check = { available: true, as_of: '2026-12-20' }
const excluded = { title: 'Gone', url: 'https://example.org/gone', origins: ['web' as const], notice: retracted }
const paper = (n: number, notice?: PublicationNotice): Paper => ({
  ...sample[0],
  id: 'W' + n,
  doi: '10.1234/work' + n,
  title: 'Titel ' + n,
  ...(notice ? { notice } : {}),
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('publication notices', () => {
  it('copies known fields only and keeps every readable warning', () => {
    for (const status of PUBLICATION_STATUSES)
      expect(noticeFromUnknown({ ...retracted, status, reason: 'PRIVATE' })).toEqual({ ...retracted, status })
    expect(noticeFromUnknown({ ...retracted, status: 'PRIVATE' })?.status).toBe('unclear')
    for (const value of [undefined, null, 'retracted', [], {}, { ...retracted, source: 'PRIVATE' }])
      expect(noticeFromUnknown(value)).toBeUndefined()
    for (const date of ['2023-02-29', '2024-13-01', '29.02.2024', '2024-02-29T10:00:00Z', 20240229])
      expect(noticeFromUnknown({ ...retracted, date })).not.toHaveProperty('date')
  })

  it('links only to an encoded DOI', () => {
    const url = (value: unknown) => noticeFromUnknown({ ...retracted, url: value })?.url
    expect(url('https://doi.org/10.1234/a%23b%3Fc<d>')).toBe('https://doi.org/10.1234/a%23b%3Fc%3Cd%3E')
    expect(url('https://doi.org/10.1234/a#b?c<d>')).toBe('https://doi.org/10.1234/a')
    expect(url('https://doi.org/10.1234/a%23b?utm_source=feed')).toBe('https://doi.org/10.1234/a%23b')
    for (const value of [
      'http://doi.org/10.1234/a',
      'https://doi.org.example.org/10.1234/a',
      'https://user:key@doi.org/10.1234/a',
      'https://doi.org/10.1234/../a',
      'https://doi.org/a b',
      'javascript:alert(1)',
      7,
    ])
      expect(url(value), String(value)).toBeUndefined()
  })

  it('never turns an uncertain match into a certain retraction', () => {
    expect(isRetracted(noticeFromUnknown(retracted))).toBe(true)
    for (const uncertain of [true, 'yes', 1, 'false'])
      expect(isRetracted(noticeFromUnknown({ ...retracted, uncertain }))).toBe(false)
    expect([undefined, corrected].map(isRetracted)).toEqual([false, false])
    expect(noticeText(possible)).toBe('Möglicherweise zurückgezogen, Zuordnung unsicher')
    expect(noticeText({ ...corrected, uncertain: true })).toBe('Korrigiert, Zuordnung unsicher')
    expect(noticeLine(retracted)).toBe(
      'Zurückgezogen laut Retraction Watch · 29. Februar 2024 · <https://doi.org/10.1234/notice>',
    )
    expect([1, 2].map(excludedText)).toEqual([
      '1 zurückgezogenes Werk ausgeschlossen',
      '2 zurückgezogene Werke ausgeschlossen',
    ])
  })

  it('separates an old answer, a failed check and a finished one', () => {
    expect(noticeCheckFromUnknown(undefined)).toBeUndefined()
    expect(noticeCheckText(undefined)).toBe('')
    expect(noticeCheckFromUnknown({ ...check, path: 'PRIVATE' })).toEqual(check)
    for (const value of [false, 'PRIVATE', {}, { available: 'yes' }])
      expect(noticeCheckFromUnknown(value)).toEqual({ available: false })
    // An unreadable notice means that the check has gaps.
    expect(noticeCheckFromUnknown(check, false)).toEqual({ ...check, available: false })
    expect(noticeCheckFromUnknown(undefined, false)).toEqual({ available: false })
    expect(noticeCheckText(check)).toBe('Publikationshinweise nach Retraction Watch, Stand 20. Dezember 2026')
    expect(noticeCheckText({ available: false })).toContain('nicht vollständig geprüft')
  })
})

describe('excluded works', () => {
  it('lists certain retractions only and marks every other row as a gap', () => {
    expect(excludedFromUnknown([excluded])).toEqual({ works: [excluded], complete: true })
    expect(excludedFromUnknown(undefined)).toEqual({ works: [], complete: true })
    const others = PUBLICATION_STATUSES.filter((status) => status !== 'retracted')
    for (const notice of [...others.map((status) => ({ ...retracted, status })), possible, { ...retracted, status: 'x' }]) {
      const rows = [excluded, { ...excluded, title: 'Kept', notice }]
      expect(excludedFromUnknown(rows), JSON.stringify(notice)).toEqual({ works: [excluded], complete: false })
      const report = publicReportFromUnknown({ ...exampleReport, excluded: rows.slice(1), notices: check })!
      expect(report).not.toHaveProperty('excluded')
      expect(report.notices).toEqual({ ...check, available: false })
      expect(asMarkdown(report)).not.toContain('Ausgeschlossene Arbeiten')
    }
  })

  it('removes access data from links and keeps the work', () => {
    const link = (url: unknown) => {
      const { works, complete } = excludedFromUnknown([{ ...excluded, url }])
      expect([works.length, complete]).toEqual([1, true])
      return works[0].url
    }
    expect(link('https://example.org/a?page=2#access_token=PRIVATE')).toBe('https://example.org/a?page=2')
    for (const query of ['page=2&api_key=PRIVATE', 'X-Amz-Signature=PRIVATE', 'sig=PRIVATE', 'access%5Ftoken=PRIVATE'])
      expect(link('https://example.org/a?' + query)).toBe('https://example.org/a')
    for (const url of ['https://user:PRIVATE@example.org/a', 'javascript:alert(1)', 'PRIVATE', 7, undefined])
      expect(link(url)).toBeUndefined()
  })
})

describe('notices in the catalog', () => {
  const searchPage = { size: 2, total: 2, fields: [], method: 'hybrid' }
  const answer = async (payload: object, query = 'q=x') => {
    vi.stubEnv('RESEARCH_BACKEND_URL', 'https://backend.invalid')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(payload)))
    return (await GET(new Request('https://example.org/api/scholar?' + query))).json()
  }

  it('passes cleaned notices through search, details and statistics', async () => {
    const work = { ...paper(1), notice: { ...retracted, reason: 'PRIVATE' } }
    const found = await answer({ ...searchPage, items: [work, paper(2)], notices: check })
    expect(found.items.map((item: Paper) => item.notice)).toEqual([retracted, undefined])
    expect(found.notices).toEqual(check)
    const group = [work]
    const detail = await answer(
      { paper: work, references: group, citedBy: [paper(2, corrected)], related: [paper(3, possible)], notices: check },
      'id=W1',
    )
    expect([detail.paper, detail.references[0]].map((item) => item.notice)).toEqual([retracted, retracted])
    expect([detail.citedBy[0], detail.related[0]].map((item) => item.notice)).toEqual([corrected, possible])
    const stats = {
      size: 2, fields: {}, years: {}, links: 1, withDoi: 2, openAccess: 0, semanticAvailable: false, notices: check,
    }
    expect(await answer(stats, 'stats=1')).toEqual(stats)
    expect(JSON.stringify([found, detail])).not.toContain('PRIVATE')
  })

  it('reports an unreadable notice as an incomplete check and leaves older servers alone', async () => {
    const damaged = await answer({ ...searchPage, items: [{ ...paper(1), notice: 'PRIVATE' }], notices: check })
    expect(damaged.items[0]).not.toHaveProperty('notice')
    expect(damaged.notices.available).toBe(false)
    expect(await answer({ ...searchPage, items: [paper(1)] })).not.toHaveProperty('notices')
  })

  it('never presents the bundled sample or Crossref as checked', async () => {
    vi.stubEnv('RESEARCH_BACKEND_URL', '')
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(Error('offline')))
    for (const query of ['q=', 'stats=1', 'id=' + sample[0].id]) {
      const result = await GET(new Request('https://example.org/api/scholar?' + query))
      expect((await result.json()).notices).toEqual({ available: false })
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ message: { items: [], 'total-results': 0 } })))
    const found = await search({ ...initial, q: 'x', method: 'crossref' }, 0, new AbortController().signal)
    expect(found.notices).toEqual({ available: false })
  })

  it('keeps a saved work and cleans its stored notice', () => {
    const stored = [{ ...paper(1), notice: { ...possible, note: 'PRIVATE' } }, { ...paper(2), notice: 'PRIVATE' }]
    const { saved, damaged } = restoreLibrary({
      getItem: (key) => (key === 'abundance.library' ? JSON.stringify(stored) : null),
    })
    expect(saved).toEqual([paper(1, possible), paper(2)])
    expect(damaged).toBe(false)
    expect(cleanMetadata(saved[0])).toEqual(saved[0])
  })

  it('shows a title warning only without a notice', () => {
    const title = 'RETRACTED: Study'
    expect(publicationWarning({ ...paper(1), title })).toContain('Titel')
    expect(publicationWarning({ ...paper(1, retracted), title })).toBe('')
  })
})

describe('notices in the reading path', () => {
  const step = { method: 'hybrid' as const, query: 'x', found: 3 }

  it('leaves out certain retractions like titles that say so, also for another copy', () => {
    expect([paper(1, retracted), paper(2, possible), paper(3, corrected)].map(withdrawn)).toEqual([true, false, false])
    const copy = { ...paper(9), doi: paper(1).doi }
    const { papers, candidates } = selectPapers([
      { step, items: [copy, paper(2, possible), paper(3)] },
      { step: { ...step, method: 'semantic' }, items: [paper(1, retracted)] },
    ])
    expect(papers.map((item) => item.id)).toEqual(['W2', 'W3'])
    expect(candidates).toBe(2)
    const detail = { paper: paper(2), references: [paper(1, retracted), paper(3)], citedBy: [], related: [] }
    expect(traceLinks([paper(2)], [detail]).map((edge) => edge.to.id)).toEqual(['W3'])
  })

  it('states a failed check once and carries warnings into Markdown', async () => {
    const run = (first?: NoticeCheck, second = first) => {
      const provider: ReadingSources = {
        stats: async () => ({
          size: 3, withDoi: 0, openAccess: 0, links: 0, fields: {}, years: {}, semanticAvailable: false,
        }),
        retrieve: async ({ method }) => ({
          items: [paper(2, possible)], total: 1, size: 3, fields: [], method, notices: first,
        }),
        detail: async (item) => ({ paper: item, references: [], citedBy: [], related: [], notices: second }),
      }
      return researchCatalog('W10001', new AbortController().signal, vi.fn(), provider)
    }
    const warning = noticeCheckText({ available: false })
    const good = await run(check, { ...check, as_of: '2026-12-01' })
    expect(good.notices).toEqual({ available: true, as_of: '2026-12-01' })
    expect(good.limitations).not.toContain(warning)
    expect(readingMarkdown(good)).toContain(noticeLine(possible))
    const failed = await run(check, { available: false })
    expect(failed.notices?.available).toBe(false)
    expect(failed.limitations.filter((line) => line === warning)).toHaveLength(1)
    const old = await run()
    expect(old).not.toHaveProperty('notices')
    expect(old.limitations).not.toContain(warning)
  })
})

describe('notices in research runs', () => {
  const [first, ...rest] = exampleReport.evidence
  const report = {
    ...exampleReport,
    evidence: [{ ...first, notice: possible }, ...rest],
    excluded: [{ ...excluded, evidence_id: 'ev-9' }],
    notices: check,
  }

  it('cleans live events', () => {
    const parse = (type: string, data: object) => parseResearchEvent(JSON.stringify({ type, data }))?.data
    const works = [{ ...excluded, evidence_id: 'ev-9', excerpt: 'PRIVATE' }, { title: 'No notice' }, 'PRIVATE']
    expect(parse('evidence.excluded', { run_id: 'r', round: 2, works })).toEqual({
      run_id: 'r', round: 2, works: [{ ...excluded, evidence_id: 'ev-9' }],
    })
    expect(parse('evidence.excluded', { round: 1, works: 'PRIVATE' })).toEqual({ round: 1, works: [] })
    const found = (notice?: unknown) => parse('evidence.discovered', { evidence: { ...first, notice } })?.evidence
    expect(found(possible)).toEqual({ ...first, notice: possible })
    expect(found('PRIVATE')).toEqual(first)
    expect(found()).toEqual(first)
  })

  it('keeps notices in shares and browser history without private fields', () => {
    const sent = {
      ...report,
      evidence: [{ ...first, notice: { ...possible, reason: 'PRIVATE' } }, ...rest],
      excluded: [{ ...report.excluded[0], excerpt: 'PRIVATE' }],
      notices: { ...check, path: 'PRIVATE' },
    }
    const parsed = publicReportFromUnknown(sent)!
    expect(parsed).toEqual(report)
    expect(publicReportFromUnknown(JSON.parse(JSON.stringify(parsed)))).toEqual(parsed)
    const storage = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => storage.set(key, value),
    })
    saveEntry({
      id: '1', query: 'q', report: 'r', sources: sent.evidence, model: 'm', createdAt: '', structuredReport: sent,
    })
    expect(getHistory()[0].structuredReport).toEqual(report)
    expect(getHistory()[0].sources[0].notice).toEqual(possible)
    expect([...storage.values()].join()).not.toContain('PRIVATE')
  })

  it('leaves older reports unchanged and never hides a damaged part', () => {
    const old = publicReportFromUnknown(exampleReport)!
    expect(old).toEqual(exampleReport)
    expect(asMarkdown(old)).not.toMatch(/Retraction Watch|zurückgezogen/i)
    for (const change of [
      { excluded: 'PRIVATE' },
      { excluded: [excluded, { ...excluded, title: ' ' }] },
      { evidence: [{ ...first, notice: { status: 'retracted' } }] },
      { notices: 'PRIVATE' },
    ])
      expect(publicReportFromUnknown({ ...report, ...change })?.notices?.available, JSON.stringify(change)).toBe(false)
    const unsafe = excludedFromUnknown([{ ...excluded, url: 'https://user:key@example.org/', origins: ['x', 'web'] }])
    expect(unsafe).toEqual({ works: [{ title: 'Gone', origins: ['web'], notice: retracted }], complete: true })
  })

  it('exports notices, excluded works and the state of the list', () => {
    const text = asMarkdown({ ...report, excluded: [{ ...excluded, title: 'Gone [now](x)' }] })
    expect(text).toContain(new URL(first.url).href + '> · ' + noticeLine(possible))
    expect(text).toContain('## Ausgeschlossene Arbeiten')
    expect(text).toContain('- Gone \\[now\\]\\(x\\) — <https://example.org/gone> · ' + noticeLine(retracted))
    expect(text).toContain(noticeCheckText(check))
    expect(asMarkdown({ ...exampleReport, notices: { available: false } })).toContain('nicht vollständig geprüft')
  })
})
