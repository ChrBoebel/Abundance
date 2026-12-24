import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  archiveEntryFromStoredRun,
  claimChecksFromUnknown,
  evaluationFromUnknown,
  filterSources,
  mergeArchiveEntries,
  metricsFromUnknown,
  publicReportFromUnknown,
  recordedRunFromUnknown,
} from './research-records'
import { GET } from '../app/api/health/route'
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

describe('retrieval diagnostics', () => {
  const usage = {
    input_tokens: 80,
    output_tokens: 20,
    total_tokens: 100,
    model_calls: 3,
    priced_calls: 3,
    cost_usd: 0.002,
  }
  const metrics = {
    duration_ms: 10,
    stage_duration_ms: {},
    event_count: 1,
    evidence_count: 1,
    claim_count: 1,
    model: 'deepseek',
    mode: 'quick',
    usage,
  }
  const embedding = {
    input_tokens: 30,
    output_tokens: 0,
    total_tokens: 30,
    model_calls: 1,
    priced_calls: 1,
    cost_usd: 0.00000123,
  }
  const artifact = (version: unknown) => ({ name: 'local-corpus-vectors', version, path: '/private' })

  it('keeps older metrics unchanged', () => {
    const parsed = metricsFromUnknown(metrics)!
    expect(parsed.usage).toEqual(usage)
    expect(parsed).not.toHaveProperty('embedding_usage')
    expect(parsed).not.toHaveProperty('corpus_search')
  })

  it('keeps the embedding share separate from an unchanged total', () => {
    const parsed = metricsFromUnknown({ ...metrics, embedding_usage: { ...embedding, provider: 'private' } })!
    expect(parsed.embedding_usage).toEqual(embedding)
    expect(parsed.usage).toEqual(usage)
    const unknown = { ...embedding, priced_calls: 0, cost_usd: null }
    const total = { ...usage, priced_calls: 2, cost_usd: null }
    expect(
      metricsFromUnknown({ ...metrics, usage: total, embedding_usage: unknown })!.embedding_usage,
    ).toEqual(unknown)
  })

  it.each([
    null,
    { ...embedding, total_tokens: 101 },
    { ...embedding, model_calls: 4, priced_calls: 4 },
    { ...embedding, cost_usd: 0.003 },
    { ...embedding, cost_usd: -1 },
    { ...embedding, priced_calls: 0 },
  ])('drops an impossible embedding share but keeps the run: %o', (value) => {
    const parsed = metricsFromUnknown({ ...metrics, embedding_usage: value })!
    expect(parsed.usage).toEqual(usage)
    expect(parsed).not.toHaveProperty('embedding_usage')
  })

  it.each([
    ['lexical-only', 'words'],
    ['e5-614241f622-passage-512-7cd55dea-v1', 'local-vectors'],
    ['openrouter-intfloat-multilingual-e5-large-1024-7cd55dea-v1', 'openrouter-vectors'],
  ])('translates %s without keeping the manifest', (version, search) => {
    const artifacts = [{ name: 'prompt', version: 'v3' }, artifact(version)]
    const parsed = metricsFromUnknown({ ...metrics, embedding_usage: embedding, manifest: { artifacts } })!
    expect(parsed.corpus_search).toBe(search)
    expect(JSON.stringify(parsed)).not.toMatch(/manifest|artifacts|private|v1/)
    expect(metricsFromUnknown(JSON.parse(JSON.stringify(parsed)))).toEqual(parsed)
  })

  it.each([
    [[artifact('e5-future-v2')]],
    [[artifact('constructor')]],
    [[artifact(null)]],
    [[artifact('lexical-only'), artifact('e5-614241f622-passage-512-7cd55dea-v1')]],
    [[{ name: 'other', version: 'lexical-only' }]],
    [{ name: 'local-corpus-vectors', version: 'lexical-only' }],
    [undefined],
  ])('ignores unknown or ambiguous search versions: %o', (artifacts) => {
    const parsed = metricsFromUnknown({ ...metrics, corpus_search: 'other', manifest: { artifacts } })!
    expect(parsed).not.toHaveProperty('corpus_search')
  })

  it.each([
    [{ retrieval_mode: 'local', rag_embeddings: 'local' }, 'local'],
    [{ retrieval_mode: 'hybrid', rag_embeddings: 'openrouter' }, 'openrouter'],
    [{ retrieval_mode: 'hybrid', rag_embeddings: 'https://private.test' }, undefined],
    [{ retrieval_mode: 'web', rag_embeddings: 'openrouter' }, undefined],
  ])('forwards only known embedding settings from %o', async (settings, expected) => {
    vi.stubEnv('ABUNDANCE_CATALOG_ONLY', '0')
    const body = { status: 'ready', corpus_kind: 'sample', ...settings }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)))
    try {
      const health = await (await GET()).json()
      expect(health.retrieval_mode).toBe(settings.retrieval_mode)
      expect(health.rag_embeddings).toBe(expected)
    } finally {
      vi.unstubAllGlobals()
      vi.unstubAllEnvs()
    }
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

describe('joint search contract', () => {
  const track = {
    origin: 'passages',
    status: 'ok',
    query_count: 3,
    hit_count: 9,
    opened_count: 2,
    used_count: 1,
  } as const
  const secret = 'PRIVATE VERBATIM PASSAGE'
  const joint = {
    ...report,
    claims: [
      {
        ...report.claims[0],
        verdict: 'supports',
        quotes: { 'ev-1': secret },
        counter_evidence: [
          { summary: 'Objection', evidence_ids: ['ev-1'], impact: 'low', quotes: { 'ev-1': secret } },
        ],
      },
    ],
    evidence: [{ ...report.evidence[0], origins: ['passages', 'web'], used: true, excerpt: secret }],
    tracks: [track, { ...track, origin: 'web', status: 'unavailable', error: secret }],
  }

  it('keeps origins, use, verdicts and tracks but no private quote', () => {
    const parsed = publicReportFromUnknown(joint)!
    expect(parsed.claims[0].verdict).toBe('supports')
    expect(parsed.claims[0].counter_evidence).toHaveLength(1)
    expect(parsed.evidence[0]).toMatchObject({ origins: ['passages', 'web'], used: true })
    expect(parsed.tracks).toEqual([track, { ...track, origin: 'web', status: 'unavailable' }])
    expect(JSON.stringify(parsed)).not.toMatch(/PRIVATE|quotes/)
    expect(publicReportFromUnknown(JSON.parse(JSON.stringify(parsed)))).toEqual(parsed)
  })

  it('keeps quotes out of browser storage and restored history', () => {
    const run = { id: 'r', status: 'completed', inquiry: { question: 'Q' }, report: joint }
    const entry = archiveEntryFromStoredRun(run)!
    expect(JSON.stringify(entry)).not.toMatch(/PRIVATE|quotes/)
    const storage = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: storage.get.bind(storage), setItem: storage.set.bind(storage) })
    try {
      // An entry that skipped the parser must be cleaned as well.
      saveEntry({ ...entry, structuredReport: joint as never, sources: joint.evidence as never })
      expect([...storage.values()].join()).not.toMatch(/PRIVATE|quotes/)
      const [saved] = getHistory()
      expect(saved.structuredReport).toEqual(entry.structuredReport)
      expect(saved.sources[0].origins).toEqual(['passages', 'web'])
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('leaves reports before the joint search unchanged', () => {
    expect(publicReportFromUnknown(report)).toEqual(report)
  })

  it('ignores unknown origins, verdicts and tracks without losing the report', () => {
    const parsed = publicReportFromUnknown({
      ...joint,
      claims: [{ ...joint.claims[0], verdict: 'future' }],
      evidence: [{ ...joint.evidence[0], origins: ['future', 'web', 'web'], used: 'yes' }],
      tracks: [{ ...track, origin: 'future' }, { ...track, hit_count: -1 }, null, track, track],
    })!
    expect(parsed.claims[0]).not.toHaveProperty('verdict')
    expect(parsed.evidence[0].origins).toEqual(['web'])
    expect(parsed.evidence[0]).not.toHaveProperty('used')
    expect(parsed.tracks).toEqual([track])
    expect(publicReportFromUnknown({ ...joint, tracks: 'x' })).not.toHaveProperty('tracks')
  })

  it('keeps the caveat of an equivalence test apart from the verdict, also in browser storage', () => {
    const note = 'Zur Einordnung: Ein Äquivalenztest prüft, ob eine Wirkung innerhalb festgelegter Grenzen liegt.'
    const read = (claim: object) =>
      publicReportFromUnknown({ ...joint, claims: [{ ...joint.claims[0], uncertainty_notes: [note], ...claim }] })!
    for (const verdict of ['supports', 'insufficient', 'not_checked'])
      expect(read({ caveat: 'equivalence_test', verdict }).claims[0]).toMatchObject({
        caveat: 'equivalence_test', verdict, uncertainty_notes: [note],
      })
    expect(read({ caveat: 'equivalence_test', verdict: undefined }).claims[0]).not.toHaveProperty('verdict')
    // The text alone is no marker, and a value of a newer server is not guessed.
    expect(read({}).claims[0]).not.toHaveProperty('caveat')
    for (const caveat of ['future', 'Equivalence_Test', '', true, null, ['equivalence_test'], { name: 'equivalence_test' }])
      expect(read({ caveat })).toEqual(read({}))

    const run = { id: 'r', status: 'completed', inquiry: { question: 'Q' }, report: read({ caveat: 'equivalence_test' }) }
    const entry = archiveEntryFromStoredRun(run)!
    const storage = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: storage.get.bind(storage), setItem: storage.set.bind(storage) })
    try {
      saveEntry(entry)
      expect(getHistory()[0].structuredReport?.claims[0].caveat).toBe('equivalence_test')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('separates claims without an answer from an unverifiable verdict', () => {
    const verification = {
      status: 'partial',
      claim_count: 2,
      verified_claim_count: 1,
      pair_count: 2,
      verified_pair_count: 1,
      supported_claim_count: 1,
      contradicted_claim_count: 0,
      insufficient_claim_count: 0,
      unverifiable_claim_count: 1,
    }
    const read = (patch: object) =>
      evaluationFromUnknown({
        total_claims: 2,
        total_sources: 1,
        claim_evidence_coverage: 1,
        challenged_claim_ratio: 0,
        primary_source_ratio: 0,
        broken_evidence_links: 0,
        open_question_count: 0,
        claim_verification: { ...verification, ...patch },
      })?.claim_verification
    expect(read({})).toEqual(verification)
    expect(read({ not_checked_claim_count: 1 })?.not_checked_claim_count).toBe(1)
    expect(read({ not_checked_claim_count: 2 })).toBeUndefined()
  })
})

describe('citations and confirmation', () => {
  const counter = { summary: 'Objection', evidence_ids: ['ev-1'], impact: 'low' } as const
  const read = (verdict: unknown, source: object = {}, track: object = {}) =>
    publicReportFromUnknown({
      ...report,
      claims: [{ ...report.claims[0], counter_evidence: [{ ...counter, verdict, quotes: { 'ev-1': 'PRIVATE' } }] }],
      evidence: [{ ...report.evidence[0], ...source }],
      tracks: [
        { origin: 'web', status: 'ok', query_count: 1, hit_count: 2, opened_count: 2, used_count: 1, ...track },
      ],
    })!

  it('keeps cited apart from used and treats missing values as unknown', () => {
    const parsed = read('supports', { cited: true, used: false, secondary: true }, { cited_count: 2 })
    expect(parsed.evidence[0]).toMatchObject({ cited: true, used: false, secondary: true })
    expect(parsed.tracks![0]).toMatchObject({ cited_count: 2, used_count: 1 })
    expect(JSON.stringify(parsed)).not.toMatch(/PRIVATE|quotes/)
    expect(publicReportFromUnknown(JSON.parse(JSON.stringify(parsed)))).toEqual(parsed)
    // Fewer cited than confirmed works is impossible, so the count is unknown.
    for (const cited_count of [null, undefined, 0, 'two'])
      expect(read(null, { cited: null, secondary: 'no' }, { cited_count }).tracks![0]).not.toHaveProperty('cited_count')
    expect(read(null, { cited: null, secondary: 'no' }).evidence[0]).not.toHaveProperty('cited')
    expect(read(null, { cited: null, secondary: 'no' }).evidence[0]).not.toHaveProperty('secondary')
  })

  it('keeps found sources apart from evaluated ones and leaves unreadable values unknown', () => {
    const parsed = read(null, { read: false }, { read_count: 1 })
    expect(parsed.evidence[0].read).toBe(false)
    expect(parsed.tracks![0]).toMatchObject({ opened_count: 2, read_count: 1 })
    expect(publicReportFromUnknown(JSON.parse(JSON.stringify(parsed)))).toEqual(parsed)
    for (const value of [undefined, null, -1, 3, 0.5, 'PRIVATE', { text: 'PRIVATE' }]) {
      const result = read(null, { read: value }, { read_count: value })
      expect(result.evidence[0]).not.toHaveProperty('read')
      expect(result.tracks![0]).not.toHaveProperty('read_count')
      expect(result.tracks![0].opened_count).toBe(2)
    }
  })

  it('never turns an unchecked or unreadable objection into a checked one', () => {
    const verdict = (value: unknown) => read(value).claims[0].counter_evidence[0].verdict
    expect(verdict('supports')).toBe('supports')
    expect(['not_checked', 'contradicts', 'future', true, {}].map(verdict)).toEqual(Array(5).fill('not_checked'))
    expect(read(null).claims[0].counter_evidence[0]).not.toHaveProperty('verdict')
  })
})

describe('web usage', () => {
  const web = {
    search_calls: 5,
    extract_calls: 1,
    fallback_searches: 1,
    failed_calls: 0,
    urls_requested: 4,
    urls_extracted: 3,
    credits: 7.5,
    unreported_calls: 1,
  }
  const metrics = {
    duration_ms: 10,
    stage_duration_ms: {},
    event_count: 1,
    evidence_count: 1,
    claim_count: 1,
    model: 'deepseek',
    mode: 'quick',
    usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2 },
  }
  it('keeps credits and unreported calls only when complete', () => {
    expect(metricsFromUnknown({ ...metrics, web_usage: { ...web, url: 'private' } })!.web_usage).toEqual(web)
    for (const value of [null, undefined, { ...web, credits: -1 }, { ...web, search_calls: undefined }])
      expect(metricsFromUnknown({ ...metrics, web_usage: value })).not.toHaveProperty('web_usage')
  })
})

describe('recorded run', () => {
  const recording = {
    recordedAt: '2026-12-24T10:00:00+00:00',
    question: 'Fixed public question?',
    graph: 'research-graph-v14',
    metrics: {
      duration_ms: 1000,
      stage_duration_ms: {},
      event_count: 9,
      evidence_count: 2,
      claim_count: 1,
      model: 'deepseek-v4.1-flash-1214',
      mode: 'quick',
      usage: { input_tokens: 2, output_tokens: 1, total_tokens: 3, model_calls: 2, priced_calls: 1, cost_usd: null },
      operations: [{ operation: 'report.write', start_ms: 5, duration_ms: 900, outcome: 'succeeded' }],
    },
    evaluation: {
      total_claims: 1,
      total_sources: 2,
      claim_evidence_coverage: 1,
      challenged_claim_ratio: 0,
      primary_source_ratio: 0,
      broken_evidence_links: 0,
      open_question_count: 0,
      claim_verification: {
        status: 'complete',
        claim_count: 1,
        verified_claim_count: 1,
        pair_count: 1,
        verified_pair_count: 1,
        supported_claim_count: 1,
        contradicted_claim_count: 0,
        insufficient_claim_count: 0,
        unverifiable_claim_count: 0,
      },
    },
    sourceUse: { used: 1, minimum: 0.5 },
    models: [{ alias: 'deepseek-v4-flash', id: 'deepseek/x', name: 'DeepSeek V4 Flash 0731' }],
    scope: { catalog: 1000, abstracts: 500, notes: 16 },
    encoders: { abstracts: 'Multilingual E5 Small (lokal)', notes: null },
    tracks: [{ origin: 'web', status: 'ok', query_count: 1, hit_count: 2, opened_count: 1, used_count: 1 }],
    searches: [
      { origin: 'web', round: 1, relation: 'supports', hits: 2, leads: 0, failed: false },
    ],
    rounds: [{ round: 1, leads: 0, opened: 0, gaps: 0, followUps: 0 }],
    sources: [
      { id: 'S1', title: 'One', url: 'https://example.org/1', origins: ['web'], used: true },
      { id: 'S2', title: 'Two', url: 'https://example.org/2', origins: ['catalog'], used: false },
    ],
    claims: [
      { id: 'A1', verdict: 'supports', pairs: [{ source: 'S1', verdict: 'supports', bound: true }], counter: ['S2'] },
    ],
  }

  it('reads a complete recording and drops unknown fields', () => {
    const [claim] = recording.claims
    const parsed = recordedRunFromUnknown({
      ...recording,
      run_id: 'PRIVATE',
      searches: [{ ...recording.searches[0], query: 'PRIVATE' }],
      claims: [{ ...claim, quotes: { S1: 'PRIVATE' }, pairs: [{ ...claim.pairs[0], quote: 'PRIVATE' }] }],
    })
    expect(parsed).toEqual(recording)
    expect(JSON.stringify(parsed)).not.toMatch(/PRIVATE|quote/)
    const extended = {
      ...recording,
      tracks: [{ ...recording.tracks[0], read_count: 1, cited_count: 1 }],
      rounds: [
        { ...recording.rounds[0], gapReviewFailed: false },
        { round: 1, leads: 0, opened: 0, followUps: 0, gapReviewFailed: true },
        { round: 2, leads: 0, opened: 0, followUps: 0 },
      ],
      sources: recording.sources.map(source => ({
        ...source, cited: true, secondary: !source.used, read: source.used,
      })),
      claims: [{ ...claim, counterVerdicts: { S2: 'not_checked' } }],
    }
    expect(recordedRunFromUnknown(extended)).toEqual(extended)
    // A zero next to a failed review is not a count.
    const [failed] = recordedRunFromUnknown({
      ...recording,
      rounds: [{ ...recording.rounds[0], gapReviewFailed: true }],
    })!.rounds
    expect(failed).toEqual({ round: 1, leads: 0, opened: 0, followUps: 0, gapReviewFailed: true })
    const statement = { ...recording, claims: [{ ...claim, statement: 'Sentence.' }] }
    expect(recordedRunFromUnknown(statement)?.claims[0].statement).toBe('Sentence.')
  })

  it.each([
    ['research-graph-v13', ['evidence.search', 'evidence.assess', 'report.synthesize']],
    ['research-graph-v14', ['evidence.search', 'evidence.read', 'evidence.read', 'report.write']],
    ['research-graph-v15', ['evidence.search', 'evidence.read', 'evidence.reread', 'report.write']],
  ])('keeps every step of a recording from %s', (graph, names) => {
    const operations = names.map((operation, i) => ({
      operation, start_ms: i * 100, duration_ms: 100, outcome: 'succeeded',
    }))
    const versioned = { ...recording, graph, metrics: { ...recording.metrics, operations } }
    expect(recordedRunFromUnknown(versioned)).toEqual(versioned)
    // The local history stores the same steps.
    expect(metricsFromUnknown(versioned.metrics)?.operations?.map(row => row.operation)).toEqual(names)
  })

  it('keeps a run without verification recognizable as not checked', () => {
    const [claim] = recording.claims
    const unchecked = {
      ...recording,
      sourceUse: { used: 0, minimum: 0.5 },
      sources: recording.sources.map(source => ({ ...source, used: false })),
      evaluation: {
        ...recording.evaluation,
        claim_verification: {
          ...recording.evaluation.claim_verification,
          status: 'disabled',
          verified_claim_count: 0,
          verified_pair_count: 0,
          supported_claim_count: 0,
          unverifiable_claim_count: 1,
          not_checked_claim_count: 1,
        },
      },
      claims: [{
        ...claim,
        verdict: 'not_checked',
        pairs: [{ source: 'S1', verdict: 'not_checked', bound: false }],
        counter: [],
      }],
    }
    expect(recordedRunFromUnknown(unchecked)).toEqual(unchecked)
    const objection = (counterVerdicts?: object) =>
      recordedRunFromUnknown({
        ...unchecked,
        claims: [{ ...unchecked.claims[0], counter: ['S2'], ...(counterVerdicts ? { counterVerdicts } : {}) }],
      })
    expect(objection({ S2: 'not_checked' })?.claims[0].counterVerdicts).toEqual({ S2: 'not_checked' })
    expect(objection({ S2: 'supports' })).toBeUndefined()
    expect(objection()).toBeUndefined()
    // Without verification, no claim may look confirmed.
    expect(recordedRunFromUnknown({ ...unchecked, claims: recording.claims })).toBeUndefined()
  })

  it('treats the placeholder and every damaged part as no recording', () => {
    const [claim] = recording.claims
    const [source] = recording.sources
    for (const change of [
      { recordedAt: 'soon' },
      { scope: { catalog: 1 } },
      { sourceUse: { used: 2, minimum: 0.5 } },
      { encoders: { notes: null } },
      { models: [] },
      { tracks: [...recording.tracks, { origin: 'future' }] },
      { searches: [{ ...recording.searches[0], failed: undefined }] },
      { rounds: [{ ...recording.rounds[0], gapReviewFailed: 'PRIVATE' }] },
      { rounds: [{ ...recording.rounds[0], gapReviewFailed: null }] },
      { rounds: [{ ...recording.rounds[0], gaps: 1, gapReviewFailed: true }] },
      { rounds: [{ ...recording.rounds[0], gaps: undefined, gapReviewFailed: false }] },
      { rounds: [{ ...recording.rounds[0], gaps: null }] },
      { rounds: [{ ...recording.rounds[0], followUps: undefined }] },
      { sources: [source, source] },
      { sources: [{ ...source, url: 'https://user:key@example.org/' }, recording.sources[1]] },
      { claims: [{ ...claim, counter: ['S9'] }] },
      { claims: [{ ...claim, counterVerdicts: { S1: 'supports' } }] },
      { claims: [{ ...claim, counterVerdicts: { S2: 'contradicts' } }] },
      { sources: [{ ...source, cited: false }, recording.sources[1]] },
      { claims: [{ ...claim, pairs: [{ ...claim.pairs[0], verdict: 'future' }] }] },
      { evaluation: undefined },
      { metrics: { ...recording.metrics, operations: [] } },
    ])
      expect(recordedRunFromUnknown({ ...recording, ...change }), JSON.stringify(change)).toBeUndefined()
    expect(recordedRunFromUnknown(null)).toBeUndefined()
  })
})
