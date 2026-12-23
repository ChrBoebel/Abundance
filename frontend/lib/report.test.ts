import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '../app/api/health/route'
import { exampleFor, selection } from './examples'
import { exampleReport } from './example-report'
import { hiddenRunIds, storeHiddenRunIds } from './history'
import { asMarkdown, groupEvidence } from './report'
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

  it('rejects a successful HTTP response without readiness', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ status: 'starting' })))
    expect((await GET()).status).toBe(503)
  })
})
