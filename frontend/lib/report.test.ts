import { afterEach, describe, expect, it, vi } from 'vitest'
import { verdictNames as shownVerdicts } from '../components/deepsearch/Verdict'
import { GET } from '../app/api/health/route'
import { exampleFor, selection } from './examples'
import { exampleReport } from './example-report'
import { hiddenRunIds, storeHiddenRunIds } from './history'
import { asMarkdown, groupEvidence, passageLabel, verdictNames, verdictNote } from './report'
import { publicReportFromUnknown } from './research-records'
import type { ClaimVerdict, PublicResearchReport } from './types'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('structured reports', () => {
  it.each(selection)('resolves every citation in $key', ({ key }) => {
    const { report: exampleReport } = exampleFor(key)
    expect(publicReportFromUnknown(exampleReport)).toEqual(exampleReport)
    const ids = new Set(exampleReport.evidence.map((item) => item.id))
    for (const claim of exampleReport.claims) {
      expect(claim.evidence_ids.length).toBeGreaterThan(0)
      for (const record of [claim, ...claim.counter_evidence]) {
        expect(record.evidence_ids.every((id) => ids.has(id))).toBe(true)
      }
    }
    expect(Object.values(groupEvidence(exampleReport, true)).flat()).toHaveLength(ids.size)
    expect(asMarkdown(exampleReport, true)).toContain('Beispielanalyse')
    expect(asMarkdown(exampleReport)).toContain(exampleReport.evidence[0].url)
  })

  it('labels corpus passages in Markdown without changing older reports', () => {
    const [first, ...rest] = exampleReport.evidence
    const passage = { text_basis: 'paraphrase', document_id: 'note-peng-2023', start: 0, end: 1104 } as const
    expect(passageLabel({ passage })).toBe('Studiennotiz · note-peng-2023 · Zeichen 0–1104')
    expect(passageLabel({ passage: { text_basis: 'abstract', document_id: 'W12', start: 300, end: 910 } })).toBe(
      'Abstract · W12 · Zeichen 300–910',
    )
    expect(passageLabel(first)).toBe('')
    const markdown = asMarkdown({ ...exampleReport, evidence: [{ ...first, passage }, ...rest] })
    expect(markdown).toContain('> · Studiennotiz · note-peng-2023 · Zeichen 0–1104')
    expect(markdown).toContain('nicht auf die Originalpublikation')
    expect(asMarkdown(exampleReport)).not.toContain('Zeichenpositionen')
  })

  it('marks a source in Markdown only if it was certainly not evaluated', () => {
    const [first, ...rest] = exampleReport.evidence
    const markdown = (read?: boolean) => asMarkdown({ ...exampleReport, evidence: [{ ...first, read }, ...rest] })
    expect(markdown(false)).toContain(new URL(first.url).href + '> · nicht ausgewertet')
    expect(markdown(true)).toBe(asMarkdown(exampleReport))
    expect(markdown()).not.toContain('nicht ausgewertet')
  })

  it('distinguishes real citation roles from search intent and counts each source once', () => {
    const groups = groupEvidence(exampleReport)
    expect(groups.both.map((source) => source.id)).toEqual(['metr'])
    expect(groups.challenges.map((source) => source.id)).toEqual(['update'])
    expect(Object.values(groups).flat()).toHaveLength(4)
    expect(groupEvidence({ ...exampleReport, claims: [] }).context).toHaveLength(4)
  })

  describe('with verdicts', () => {
    const [first, second, third, fourth] = exampleReport.evidence
    const judged = (...claims: [ClaimVerdict | undefined, string[], string[]?][]): PublicResearchReport => ({
      ...exampleReport,
      claims: claims.map(([verdict, evidence_ids, counter = []], i) => ({
        ...exampleReport.claims[0],
        id: 'claim-' + i,
        statement: 'Aussage ' + i,
        ...(verdict ? { verdict } : {}),
        evidence_ids,
        counter_evidence: counter.length ? [{ summary: 'Einwand', evidence_ids: counter, impact: 'low' }] : [],
      })),
    })
    const ids = (report: PublicResearchReport) =>
      Object.fromEntries(Object.entries(groupEvidence(report)).map(([key, items]) => [key, items.map((s) => s.id)]))
    const none = { supports: [], challenges: [], context: [], both: [], unconfirmed: [] }

    it('counts a source as support only through a confirmed claim, whatever `used` says', () => {
      const report = judged(
        ['supports', [first.id]],
        // The first source also serves a refuted claim. It still backs the other one.
        ['contradicts', [first.id, second.id]],
        ['insufficient', [second.id], [third.id]],
      )
      const cited = { ...report, evidence: report.evidence.map((item) => ({ ...item, used: true })) }
      expect(ids(cited)).toEqual({
        ...none,
        supports: [first.id],
        unconfirmed: [second.id],
        challenges: [third.id],
        context: [fourth.id],
      })
      expect(ids(judged(['supports', [first.id], [first.id]])).both).toEqual([first.id])
      expect(ids(judged(['unverifiable', [first.id], [first.id]])).challenges).toEqual([first.id])
    })

    it('keeps an unchecked objection apart from a confirmed one', () => {
      const report = judged(['supports', [first.id], [second.id]], ['not_checked', [first.id], [third.id]])
      const verdicts = ['supports', 'not_checked'] as const
      report.claims.forEach((claim, i) => (claim.counter_evidence[0].verdict = verdicts[i]))
      expect(ids(report)).toEqual({
        ...none,
        supports: [first.id],
        challenges: [second.id],
        unconfirmed: [third.id],
        context: [fourth.id],
      })
      const markdown = asMarkdown(report)
      expect(markdown).toContain('**Einwand:** Einwand [2]')
      expect(markdown).toContain('**Einwand, nicht geprüft:** Einwand [3]')
      // A source keeps its confirmed role even if an unchecked objection cites it too.
      report.claims[1].counter_evidence[0].evidence_ids = [second.id, first.id]
      expect(ids(report)).toMatchObject({ supports: [first.id], challenges: [second.id], unconfirmed: [] })
    })

    it('separates confirmed claims in Markdown and names every verdict', () => {
      const markdown = asMarkdown(
        judged(['insufficient', [first.id]], ['supports', [first.id]], ['contradicts', [first.id]], [undefined, [first.id]]),
      )
      const [, supported, others] = markdown.split(/## (?:Durch Quellen gestützt|Nicht bestätigt)\n/)
      expect(supported.match(/### Aussage \d/g)).toEqual(['### Aussage 1'])
      expect(others.match(/### Aussage \d/g)).toEqual(['### Aussage 0', '### Aussage 2', '### Aussage 3'])
      expect(supported).toContain('**Prüfergebnis:** Durch die Quelle gestützt')
      expect(supported.trimStart().startsWith(verdictNote)).toBe(true)
      expect(others).toContain('**Prüfergebnis:** Beleg reicht nicht aus')
      expect(others).toContain('**Prüfergebnis:** Quelle widerspricht')
      expect(markdown).not.toContain('## Kernaussagen')
      const refuted = asMarkdown(judged(['contradicts', [first.id]]))
      expect(refuted).toContain('Keine Aussage dieses Berichts wurde durch ihre Quellen bestätigt.')
      expect(refuted).not.toContain(verdictNote)
    })

    it('never suggests confirmation for a run without verification', () => {
      const report = judged(['not_checked', [first.id]], ['not_checked', [second.id]])
      expect(ids(report)).toEqual({ ...none, unconfirmed: [first.id, second.id], context: [third.id, fourth.id] })
      const markdown = asMarkdown(report)
      expect(markdown).toContain('## Aussagen ohne Prüfergebnis')
      expect(markdown).toContain('Keine Aussage gilt als bestätigt.')
      expect(markdown.match(/\*\*Prüfergebnis:\*\* Ohne Prüfergebnis/g)).toHaveLength(2)
      expect(markdown).not.toMatch(/gestützt|Gestützt|## Kernaussagen|\*\*Konfidenz:\*\*/)
      expect(markdown.match(/\*\*Konfidenz laut Modell:\*\*/g)).toHaveLength(3)
    })

    it('uses the names that the report shows and leaves reports without verdicts alone', () => {
      expect(verdictNames).toEqual(shownVerdicts)
      expect(groupEvidence(exampleReport)).not.toHaveProperty('unconfirmed')
      expect(asMarkdown(exampleReport)).toContain('## Kernaussagen')
      expect(asMarkdown(exampleReport)).not.toMatch(/Prüfergebnis|Nicht bestätigt|laut Modell|Gestützt/)
    })
  })

  it('keeps hidden runs local and allows restoring them', () => {
    const storage = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: storage.get.bind(storage), setItem: storage.set.bind(storage) })
    expect(storeHiddenRunIds(['run-1'])).toBe(true)
    expect(hiddenRunIds()).toEqual(['run-1'])
    storeHiddenRunIds([])
    expect(hiddenRunIds()).toEqual([])
  })
})

describe('readiness projection', () => {
  it('only treats a nonempty index as ready in explicit catalog-only mode', async () => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '1')
    const probe = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ size: 1008 }))
      .mockResolvedValueOnce(Response.json({ size: 0 }))
    vi.stubGlobal('fetch', probe)
    expect(await (await GET()).json()).toMatchObject({ service: 'catalog', works: 1008, status: 'healthy' })
    expect(probe.mock.calls[0][0].pathname).toBe('/api/v1/scholar/stats')
    expect((await GET()).status).toBe(503)
  })

  it('does not use a catalog response as research readiness', async () => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '0')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ size: 1008 })))
    expect((await GET()).status).toBe(503)
  })

  it('matches the UI and staging smoke test', async () => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '0')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ status: 'ready' })))
    expect(await (await GET()).json()).toMatchObject({ frontend: 'healthy', backend: 'healthy' })
  })

  it.each([
    [{ retrieval_mode: 'web', corpus_kind: 'sample' }, { retrieval_mode: 'web' }],
    [{ retrieval_mode: 'local', corpus_kind: 'sample' }, { retrieval_mode: 'local', corpus_kind: 'sample' }],
    [{ retrieval_mode: 'hybrid', corpus_kind: 'configured' }, { retrieval_mode: 'hybrid', corpus_kind: 'configured' }],
    [{ retrieval_mode: 'local', corpus_kind: '/private/corpus' }, {}],
    [{ retrieval_mode: 'other' }, {}],
  ])('forwards only known retrieval settings from %o', async (settings, expected) => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '0')
    const body = { status: 'ready', version: '1', corpus_path: '/private/corpus', ...settings }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)))
    expect(await (await GET()).json()).toEqual({
      status: 'healthy',
      frontend: 'healthy',
      backend: 'healthy',
      backendVersion: '1',
      timestamp: expect.any(String),
      ...expected,
    })
  })

  it('omits retrieval settings in catalog-only mode', async () => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '1')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ size: 1, retrieval_mode: 'web' })))
    expect(await (await GET()).json()).not.toHaveProperty('retrieval_mode')
  })

  it('rejects a successful HTTP response without readiness', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ status: 'starting' })))
    expect((await GET()).status).toBe(503)
  })
})
