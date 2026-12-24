import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '../app/api/health/route'
import { exampleFor, selection } from './examples'
import { exampleReport } from './example-report'
import { hiddenRunIds, storeHiddenRunIds } from './history'
import { asMarkdown, groupEvidence, passageLabel } from './report'
import { publicReportFromUnknown } from './research-records'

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

  it('distinguishes real citation roles from search intent and counts each source once', () => {
    const groups = groupEvidence(exampleReport)
    expect(groups.both.map((source) => source.id)).toEqual(['metr'])
    expect(groups.challenges.map((source) => source.id)).toEqual(['update'])
    expect(Object.values(groups).flat()).toHaveLength(4)
    expect(groupEvidence({ ...exampleReport, claims: [] }).context).toHaveLength(4)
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
