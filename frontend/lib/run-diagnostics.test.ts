import { describe, expect, it } from 'vitest'
import recorded from './example-trace.json'
import hybrid from './hybrid-trace.json'
import { evaluationFromUnknown, metricsFromUnknown } from './research-records'
import { timeline, reviewCoverage } from './run-diagnostics'
import type { RunOperation } from './types'

const { evaluation, metrics } = recorded
const review = evaluation.claim_verification
const parsed = metricsFromUnknown(metrics)!

describe('measured DeepSearch trace', () => {
  it('distinguishes partial cost reporting from a measured zero and accepts legacy traces', () => {
    const read = (model_calls: number, priced_calls: number, cost_usd: number | null) =>
      metricsFromUnknown({ ...metrics, usage: { ...metrics.usage, model_calls, priced_calls, cost_usd } })
    expect(read(3, 2, null)?.usage).toMatchObject({ model_calls: 3, priced_calls: 2, cost_usd: null })
    expect(read(3, 3, 0)?.usage.cost_usd).toBe(0)
    expect(read(0, 0, null)?.usage.model_calls).toBe(0)
    expect(read(3, 2, 0.1)).toBeUndefined()
    expect(read(2, 3, 0.1)).toBeUndefined()
    expect(read(1, 1, null)).toBeUndefined()
    expect(parsed.usage.cost_usd).toBe(metrics.usage.cost_usd)
  })
  it('distinguishes partial verification from a successful stream in the second study', () => {
    const second = metricsFromUnknown(hybrid.metrics)!
    expect(second).toEqual(hybrid.metrics)
    const report = evaluationFromUnknown(hybrid.evaluation)
    expect(report).toEqual(hybrid.evaluation)
    expect(reviewCoverage(report?.claim_verification)).toBe('2 von 5 Aussagen geprüft')
    expect(report?.claim_verification?.unverifiable_claim_count).toBe(3)
    expect(timeline(second)?.checks).toBe(49)
    for (const { sourceUse, evaluation } of [recorded, hybrid]) {
      expect(sourceUse.used).toBe(2)
      expect(sourceUse.used / evaluation.total_sources).toBeLessThan(sourceUse.minimum)
    }
  })
  it('replays the exact aggregate counters without report content or provider payloads', () => {
    expect(parsed).toEqual(metrics)
    expect(evaluationFromUnknown(evaluation)).toEqual(evaluation)
    expect(reviewCoverage(evaluationFromUnknown(evaluation)?.claim_verification)).toEqual(
      '4 von 4 Aussagen geprüft',
    )
    expect(review.supported_claim_count).toBe(1)
    expect(review.insufficient_claim_count).toBe(3)
    const trace = timeline(parsed)!
    expect(trace.checks).toBe(48)
    expect(trace.spans.map((s) => s.label)).toEqual([
      'Suchplan',
      'Websuche 1',
      'Websuche 2',
      'Websuche 3',
      'Quellenprüfung',
      'Synthese',
      'Aussagenprüfung',
    ])
    expect(trace.ticks.map((s) => s.label)).toEqual(['0 s', '15 s', '30 s', '45 s', '60 s', '75 s'])
    expect(trace.spans.every((s) => s.left >= 0 && s.width >= 0 && s.left + s.width <= 100.0001)).toBe(true)
  })
  it('merges overlapping spans and keeps independent starting offsets from the SSE stream', () => {
    const operation = { operation: 'evidence.search', outcome: 'succeeded', duration_ms: 4_000 }
    const data = {
      ...metrics,
      duration_ms: 10_000,
      manifest: { started_at: '2026-01-19T13:00:00Z', run_id: 'private' },
      operations: [
        { ...operation, started_at: '2026-01-19T13:00:03Z', query: 'private' },
        { ...operation, started_at: '2026-01-19T13:00:01Z', outcome: 'failed', failure_code: 'private' },
      ],
    }
    const clean = metricsFromUnknown(data)!
    expect(JSON.stringify(clean)).not.toContain('private')
    expect(metricsFromUnknown(clean)).toEqual(clean)
    const t = timeline(clean)!
    expect(t.spans.map((s) => s.left)).toEqual([10, 30])
    expect(t.spans[0].outcome).toBe('failed')
    expect(t.shares[0].share).toBe(60)
    const rows = [
      ...clean.operations!,
      { operation: 'claim.verify', duration_ms: 6000, start_ms: 4000, outcome: 'succeeded' },
    ] satisfies RunOperation[]
    expect(timeline({ ...clean, operations: rows })?.shares).toEqual([])
  })
  it('omits invalid spans without dropping the surrounding run', () => {
    for (const patch of [
      { start_ms: -1 },
      { duration_ms: 90000 },
      { operation: 'unknown' },
      { outcome: 'other' },
    ]) {
      const result = metricsFromUnknown({ ...metrics, operations: [{ ...metrics.operations[0], ...patch }] })
      expect(result?.operations).toBeUndefined()
      expect(result?.usage).toEqual(metrics.usage)
    }
    expect(timeline({ ...parsed, duration_ms: 0 })).toBeUndefined()
    expect(timeline({ ...parsed, operations: undefined })).toBeUndefined()
  })
  it('shows the steps of a joint run and skips only a step it does not know', () => {
    const names = [
      'plan.create',
      'evidence.search',
      'evidence.search',
      'evidence.open',
      'works.screen',
      'evidence.read',
      'evidence.read',
      'future.step',
      'evidence.reread',
      'evidence.gaps',
      'claims.compose',
      'claims.units',
      'claim.verify',
      'claims.repair',
      'report.write',
    ]
    const steps = names.map((operation, i) => ({
      operation,
      start_ms: i * 100,
      duration_ms: 100,
      outcome: 'succeeded',
    }))
    const duration_ms = names.length * 100
    const clean = metricsFromUnknown({ ...metrics, duration_ms, operations: steps })!
    expect(clean.operations).toHaveLength(names.length - 1)
    expect(metricsFromUnknown(clean)).toEqual(clean)
    const trace = timeline(clean)!
    expect(trace.spans.map((s) => s.label)).toEqual([
      'Suchplan',
      'Suche 1',
      'Suche 2',
      'Original öffnen',
      'Titel auswählen',
      'Quelle lesen 1',
      'Quelle lesen 2',
      'Quelle erneut lesen',
      'Lückenprüfung',
      'Aussagen formulieren',
      'Einheiten korrigieren',
      'Aussagenprüfung',
      'Aussagen nachbessern',
      'Bericht schreiben',
    ])
    expect(trace.shares.map((s) => Math.round(s.share))).toEqual([33, 33, 27])
    // A damaged known step would leave a silent hole, so the timeline is omitted.
    const damaged = [...steps, { ...steps[0], duration_ms: -1 }]
    expect(metricsFromUnknown({ ...metrics, duration_ms, operations: damaged })?.operations).toBeUndefined()
  })
  it('distinguishes partial verification, failed checks and disabled reviews', () => {
    const partial = {
      ...review,
      status: 'partial',
      verified_claim_count: 2,
      verified_pair_count: 2,
      insufficient_claim_count: 1,
      unverifiable_claim_count: 2,
    }
    for (const [status, label] of [
      ['disabled', 'deaktiviert'],
      ['unavailable', 'nicht verfügbar'],
      ['partial', '2 von 4 Aussagen geprüft'],
    ]) {
      const check =
        status === 'partial'
          ? partial
          : {
              ...partial,
              status,
              verified_claim_count: 0,
              verified_pair_count: 0,
              supported_claim_count: 0,
              insufficient_claim_count: 0,
              unverifiable_claim_count: 4,
            }
      expect(
        reviewCoverage(
          evaluationFromUnknown({ ...evaluation, claim_verification: check })?.claim_verification,
        ),
      ).toContain(label)
    }
  })
  it('never promotes malformed counts or absent review metadata into a positive assessment', () => {
    for (const patch of [
      { status: 'unavailable' },
      { status: 'maybe' },
      { verified_claim_count: -1 },
      { pair_count: 1 },
      { verified_pair_count: 2 },
      { claim_count: 5 },
      { supported_claim_count: 4 },
      { supported_claim_count: 0.5 },
      { unverifiable_claim_count: -1 },
    ]) {
      expect(
        evaluationFromUnknown({ ...evaluation, claim_verification: { ...review, ...patch } })
          ?.claim_verification,
      ).toBeUndefined()
    }
    expect(
      evaluationFromUnknown({ ...evaluation, claim_verification: null })?.claim_verification,
    ).toBeUndefined()
    expect(
      evaluationFromUnknown({
        ...evaluation,
        evidence_assessment: { ...evaluation.evidence_assessment, assessed_count: 7 },
      })?.evidence_assessment,
    ).toBeUndefined()
    expect(evaluationFromUnknown({ ...evaluation, claim_evidence_coverage: 2 })).toBeUndefined()
  })
})
