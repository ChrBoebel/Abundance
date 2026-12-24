import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  archiveEntryFromStoredRun,
  claimChecksFromUnknown,
  filterSources,
  mergeArchiveEntries,
  publicReportFromUnknown,
} from './research-records'
import { getHistory, saveEntry } from './history'
import type { ClaimCheck, ClaimVerification, ReportEvaluation, Source } from './types'

const report = {
  inquiry_id: 'inq-1',
  title: 'Evidence review',
  summary: 'The result remains conditional.',
  confidence: 'medium',
  claims: [
    {
      id: 'claim-1',
      statement: 'The proposition is supported.',
      evidence_ids: ['ev-1'],
      counter_evidence: [],
      confidence: 'medium',
      uncertainty_notes: [],
    },
  ],
  evidence: [
    {
      id: 'ev-1',
      title: 'Official source',
      url: 'https://example.org/source',
      relation: 'supports',
      source_kind: 'primary',
      is_primary: true,
      published_at: null,
    },
  ],
  open_questions: [],
  markdown: '# Evidence review',
  completed_at: '2026-08-25T10:00:00Z',
} as const

describe('research record adapters', () => {
  it('accepts the public report contract and rejects unsafe evidence URLs', () => {
    expect(publicReportFromUnknown(report)?.evidence).toHaveLength(1)
    expect(
      publicReportFromUnknown({
        ...report,
        evidence: [{ ...report.evidence[0], url: 'javascript:alert(1)' }],
      })?.evidence,
    ).toEqual([])
  })

  it('keeps only valid passage locations without corpus text', () => {
    const passage = { text_basis: 'abstract', document_id: 'W123', start: 300, end: 910 }
    const parse = (value: unknown) =>
      publicReportFromUnknown({ ...report, evidence: [{ ...report.evidence[0], passage: value }] })!
        .evidence[0]
    expect(parse({ ...passage, text: 'private', path: '/corpus' }).passage).toEqual(passage)
    expect(parse({ ...passage, start: 0, end: 8000 }).passage?.end).toBe(8000)
    for (const change of [
      { text_basis: 'fulltext' },
      { document_id: '../corpus' },
      { document_id: 'W1\n' },
      { document_id: '' },
      { start: -1 },
      { start: 910 },
      { start: 1.5 },
      { start: '300' },
      { end: 8001 },
    ]) {
      const source = parse({ ...passage, ...change })
      expect(source.id).toBe('ev-1')
      expect(source).not.toHaveProperty('passage')
    }
    expect(publicReportFromUnknown(report)!.evidence[0]).not.toHaveProperty('passage')

    const storage = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: storage.get.bind(storage), setItem: storage.set.bind(storage) })
    const source = { ...report.evidence[0], passage: { ...passage, text: 'private' } } as unknown as Source
    saveEntry({
      id: 'run',
      query: 'Q',
      report: 'R',
      sources: [source],
      model: 'mercury',
      createdAt: report.completed_at,
    })
    expect(getHistory()[0].sources[0].passage).toEqual(passage)
    expect([...storage.values()].join()).not.toContain('private')
    vi.unstubAllGlobals()
  })

  it('maps completed stored runs into canonical archive entries', () => {
    const entry = archiveEntryFromStoredRun({
      id: 'run-123',
      inquiry: { question: 'What does the evidence show?' },
      model: 'mercury',
      mode: 'balanced',
      status: 'completed',
      report,
      created_at: '2026-08-25T09:00:00Z',
    })

    expect(entry?.runId).toBe('run-123')
    expect(entry?.report).toBe('# Evidence review')
    expect(entry?.sources[0].is_primary).toBe(true)
  })

  it('filters source relations and merges by stable run ID', () => {
    const sources: Source[] = [
      report.evidence[0],
      { ...report.evidence[0], id: 'ev-2', relation: 'challenges' as const, is_primary: false },
    ]
    expect(filterSources(sources, 'primary')).toHaveLength(1)
    expect(filterSources(sources, 'challenges')[0].id).toBe('ev-2')

    const local = [
      {
        id: 'local',
        runId: 'run-1',
        query: 'Q',
        report: 'local',
        sources: [],
        model: 'mercury',
        createdAt: '2026-08-25T10:00:00Z',
      },
    ]
    const remote = [{ ...local[0], id: 'run-1', report: 'remote' }]
    expect(mergeArchiveEntries(local, remote)).toHaveLength(1)
    expect(mergeArchiveEntries(local, remote)[0].report).toBe('remote')
  })
})

describe('private claim verification', () => {
  const subject = publicReportFromUnknown({
    ...report,
    claims: [
      {
        ...report.claims[0],
        evidence_ids: ['ev-1', 'ev-2'],
        counter_evidence: [{ summary: 'A separate objection.', evidence_ids: ['ev-3'], impact: 'high' }],
      },
    ],
    evidence: ['ev-1', 'ev-2', 'ev-3'].map((id) => ({ ...report.evidence[0], id })),
  })!
  const support: ClaimCheck = {
    claim_id: 'claim-1',
    evidence_id: 'ev-1',
    verdict: 'supports',
    has_exact_quote: true,
  }
  const contrary: ClaimCheck = { ...support, evidence_id: 'ev-2', verdict: 'contradicts' }
  const review = (overrides: Partial<ClaimVerification> = {}): ReportEvaluation => ({
    total_claims: 1,
    total_sources: 3,
    claim_evidence_coverage: 1,
    challenged_claim_ratio: 1,
    primary_source_ratio: 1,
    broken_evidence_links: 0,
    open_question_count: 0,
    claim_verification: {
      status: 'complete',
      claim_count: 1,
      verified_claim_count: 1,
      pair_count: 2,
      verified_pair_count: 2,
      supported_claim_count: 0,
      contradicted_claim_count: 1,
      insufficient_claim_count: 0,
      unverifiable_claim_count: 0,
      ...overrides,
    },
  })
  const pairs = [support, contrary]

  afterEach(() => vi.unstubAllGlobals())

  it('keeps both verdicts when a contradiction takes precedence in the summary', () => {
    expect(claimChecksFromUnknown(pairs, subject, review())).toEqual(pairs)
    expect(
      claimChecksFromUnknown(
        pairs,
        subject,
        review({
          supported_claim_count: 1,
          contradicted_claim_count: 0,
        }),
      ),
    ).toBeUndefined()
    const insufficient: ClaimCheck = { ...contrary, verdict: 'insufficient', has_exact_quote: false }
    expect(
      claimChecksFromUnknown(
        [support, insufficient],
        subject,
        review({
          supported_claim_count: 1,
          contradicted_claim_count: 0,
        }),
      ),
    ).toEqual([support, insufficient])
  })

  it('distinguishes an explicit unverifiable verdict, a missing pair and unavailable detail', () => {
    const verdict: ClaimCheck = { ...support, verdict: 'unverifiable', has_exact_quote: false }
    const partial = {
      status: 'partial',
      verified_pair_count: 1,
      contradicted_claim_count: 0,
      unverifiable_claim_count: 1,
    } as const
    expect(claimChecksFromUnknown([verdict], subject, review(partial))).toEqual([verdict])
    const empty = { ...partial, verified_pair_count: 0, verified_claim_count: 0 }
    expect(claimChecksFromUnknown([], subject, review(empty))).toEqual([])
    expect(claimChecksFromUnknown(undefined, subject, review(empty))).toBeUndefined()
    expect(claimChecksFromUnknown([], subject, review({ ...empty, status: 'disabled' }))).toBeUndefined()
    expect(claimChecksFromUnknown(pairs, subject, undefined)).toBeUndefined()
  })

  it('rejects undeclared fields, unbound rows, unsupported verdicts and quotes and stale totals', () => {
    for (const invalid of [
      [],
      [support],
      [contrary, contrary],
      [null, contrary],
      [{ ...support, evidence_id: 'ev-3' }, contrary],
      [{ ...support, claim_id: 'another' }, contrary],
      [{ ...support, private: 'do not copy' }, contrary],
      [{ ...support, has_exact_quote: false }, contrary],
      [support, { ...contrary, has_exact_quote: false }],
      [{ ...support, verdict: 'agrees' }, contrary],
    ])
      expect(claimChecksFromUnknown(invalid, subject, review())).toBeUndefined()
    expect(claimChecksFromUnknown(pairs, subject, review({ status: 'partial' }))).toBeUndefined()
    expect(claimChecksFromUnknown(pairs, subject, review({ verified_claim_count: 0 }))).toBeUndefined()
    expect(
      claimChecksFromUnknown(
        pairs,
        { ...subject, evidence: subject.evidence.map((ev) => ({ ...ev, id: 'ev-1' })) },
        review(),
      ),
    ).toBeUndefined()
    expect(
      claimChecksFromUnknown(
        pairs,
        { ...subject, claims: [{ ...subject.claims[0], evidence_ids: ['ev-1', 'missing'] }] },
        review(),
      ),
    ).toBeUndefined()
  })

  it('restores details only via authenticated history and drops them from legacy cache reads and writes', () => {
    const stored = {
      id: 'run-1',
      status: 'completed',
      inquiry: { question: 'Q' },
      report: subject,
      evaluation: review(),
      claim_checks: pairs,
    }
    const entry = archiveEntryFromStoredRun(stored)!
    expect(entry.claimChecks).toEqual(pairs)
    expect(archiveEntryFromStoredRun({ ...stored, claim_checks: undefined })?.claimChecks).toBeUndefined()
    const stale = JSON.stringify([
      {
        ...entry,
        sources: [
          { ...subject.evidence[0], claim_checks: pairs },
          { title: 'Private link', url: 'https://reader@example.org' },
        ],
      },
    ])
    const storage = new Map([['abundance_history', stale]])
    vi.stubGlobal('localStorage', { getItem: storage.get.bind(storage), setItem: storage.set.bind(storage) })
    expect(getHistory()[0].sources).toEqual([subject.evidence[0]])
    expect(getHistory()[0].claimChecks).toBeUndefined()
    saveEntry(entry)
    expect(storage.get('abundance_history')).not.toMatch(/claimChecks|claim_checks|has_exact_quote/)
    const [restored] = mergeArchiveEntries(getHistory(), [entry])
    expect(restored.claimChecks).toEqual(pairs)
  })
})
