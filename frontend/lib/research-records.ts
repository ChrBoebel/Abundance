/** Runtime-safe adapters for streamed and persisted research records. */

import type {
  ClaimCheck,
  ClaimVerification,
  EvidenceAssessment,
  EvidencePassage,
  PublicResearchReport,
  ReportEvaluation,
  ResearchArchiveEntry,
  ReviewStatus,
  RunMetrics,
  RunOperation,
  Source,
  StoredResearchRun,
} from './types'

type UnknownRecord = Record<string, unknown>

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string')
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

function isReviewStatus(value: unknown): value is ReviewStatus {
  return value === 'complete' || value === 'partial' || value === 'disabled' || value === 'unavailable'
}

function assessmentFromUnknown(value: unknown, total: number): EvidenceAssessment | undefined {
  if (!isRecord(value) || !isReviewStatus(value.status) || value.evidence_count !== total ||
    !isCount(value.assessed_count) || value.assessed_count > total) return undefined
  const { status, assessed_count } = value
  if (status === 'complete' && assessed_count !== total) return undefined
  if ((status === 'disabled' || status === 'unavailable') && assessed_count) return undefined
  return { status, assessed_count, evidence_count: total }
}

function verificationFromUnknown(value: unknown, total: number): ClaimVerification | undefined {
  if (!isRecord(value) || !isReviewStatus(value.status) || value.claim_count !== total) return undefined
  const { status, verified_claim_count, pair_count, verified_pair_count,
    supported_claim_count, contradicted_claim_count, insufficient_claim_count, unverifiable_claim_count } = value
  if (!isCount(verified_claim_count) || !isCount(pair_count) || !isCount(verified_pair_count) ||
      !isCount(supported_claim_count) || !isCount(contradicted_claim_count) ||
      !isCount(insufficient_claim_count) || !isCount(unverifiable_claim_count)) return undefined
  const judged = supported_claim_count + contradicted_claim_count + insufficient_claim_count
  if (judged + unverifiable_claim_count !== total || judged > verified_claim_count ||
    verified_claim_count > total || verified_claim_count > verified_pair_count ||
    verified_pair_count > pair_count || (status === 'complete' && verified_pair_count !== pair_count) ||
    ((status === 'disabled' || status === 'unavailable') && verified_pair_count)) return undefined
  return { status, claim_count: total, verified_claim_count, pair_count, verified_pair_count,
    supported_claim_count, contradicted_claim_count, insufficient_claim_count, unverifiable_claim_count }
}

// Copy the location only. Passage text must never enter shares or browser storage.
function passageFromUnknown(value: unknown): EvidencePassage | undefined {
  if (!isRecord(value)) return undefined
  const { text_basis, document_id, start, end } = value
  if ((text_basis !== 'abstract' && text_basis !== 'paraphrase') ||
    typeof document_id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(document_id) ||
    !isCount(start) || !isCount(end) || start >= end || end > 8000) return undefined
  return { text_basis, document_id, start, end }
}

export function sourceFromUnknown(value: unknown): Source | null {
  if (!isRecord(value) || typeof value.title !== 'string' || typeof value.url !== 'string') {
    return null
  }
  try {
    const parsed = new URL(value.url)
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) return null
  } catch {
    return null
  }
  const relations = ['supports', 'challenges', 'context'] as const
  const passage = passageFromUnknown(value.passage)
  const sourceKinds = ['primary', 'secondary', 'academic', 'news', 'other'] as const
  return {
    ...(typeof value.id === 'string' ? { id: value.id } : {}),
    title: value.title,
    url: value.url,
    ...(relations.includes(value.relation as typeof relations[number])
      ? { relation: value.relation as Source['relation'] }
      : {}),
    ...(sourceKinds.includes(value.source_kind as typeof sourceKinds[number])
      ? { source_kind: value.source_kind as Source['source_kind'] }
      : {}),
    ...(typeof value.is_primary === 'boolean' ? { is_primary: value.is_primary } : {}),
    ...(typeof value.published_at === 'string' || value.published_at === null
      ? { published_at: value.published_at }
      : {}),
    ...(passage ? { passage } : {}),
  }
}

export function publicReportFromUnknown(value: unknown): PublicResearchReport | null {
  if (!isRecord(value)) return null
  if (
    typeof value.inquiry_id !== 'string' ||
    typeof value.title !== 'string' ||
    typeof value.summary !== 'string' ||
    typeof value.markdown !== 'string' ||
    typeof value.completed_at !== 'string' ||
    !['low', 'medium', 'high'].includes(String(value.confidence)) ||
    !Array.isArray(value.claims) ||
    !Array.isArray(value.evidence) ||
    !Array.isArray(value.open_questions)
  ) return null

  const claims = value.claims.flatMap(item => {
    if (
      !isRecord(item) ||
      typeof item.id !== 'string' ||
      typeof item.statement !== 'string' ||
      !isStringArray(item.evidence_ids) ||
      !Array.isArray(item.counter_evidence) ||
      !['low', 'medium', 'high'].includes(String(item.confidence)) ||
      !isStringArray(item.uncertainty_notes)
    ) return []
    const counterEvidence = item.counter_evidence.flatMap(counter => {
      if (
        !isRecord(counter) ||
        typeof counter.summary !== 'string' ||
        !isStringArray(counter.evidence_ids) ||
        !['low', 'medium', 'high'].includes(String(counter.impact))
      ) return []
      return [{
        summary: counter.summary,
        evidence_ids: counter.evidence_ids,
        impact: counter.impact as 'low' | 'medium' | 'high',
      }]
    })
    return [{
      id: item.id,
      statement: item.statement,
      evidence_ids: item.evidence_ids,
      counter_evidence: counterEvidence,
      confidence: item.confidence as 'low' | 'medium' | 'high',
      uncertainty_notes: item.uncertainty_notes,
    }]
  })

  const evidence = value.evidence.flatMap(item => {
    const source = sourceFromUnknown(item)
    if (!source?.id || !source.relation || !source.source_kind || source.is_primary === undefined) {
      return []
    }
    return [{
      id: source.id,
      title: source.title,
      url: source.url,
      relation: source.relation,
      source_kind: source.source_kind,
      is_primary: source.is_primary,
      published_at: source.published_at,
      ...(source.passage ? { passage: source.passage } : {}),
    }]
  })

  const openQuestions = value.open_questions.flatMap(item => {
    if (
      !isRecord(item) ||
      typeof item.question !== 'string' ||
      typeof item.why_it_matters !== 'string'
    ) return []
    return [{
      question: item.question,
      why_it_matters: item.why_it_matters,
      ...(typeof item.suggested_next_step === 'string' || item.suggested_next_step === null
        ? { suggested_next_step: item.suggested_next_step }
        : {}),
    }]
  })

  return {
    inquiry_id: value.inquiry_id,
    title: value.title,
    summary: value.summary,
    confidence: value.confidence as 'low' | 'medium' | 'high',
    claims,
    evidence,
    open_questions: openQuestions,
    markdown: value.markdown,
    completed_at: value.completed_at,
  }
}

export function evaluationFromUnknown(value: unknown): ReportEvaluation | undefined {
  if (!isRecord(value)) return undefined
  const { total_claims, total_sources, claim_evidence_coverage, challenged_claim_ratio,
    primary_source_ratio, broken_evidence_links, open_question_count } = value
  const ratio = (x: unknown): x is number => isFiniteNumber(x) && x >= 0 && x <= 1
  if (!isCount(total_claims) || !isCount(total_sources) || !isCount(broken_evidence_links) ||
    !isCount(open_question_count) || !ratio(claim_evidence_coverage) || !ratio(challenged_claim_ratio) ||
    !ratio(primary_source_ratio)) return undefined
  return { total_claims, total_sources, claim_evidence_coverage, challenged_claim_ratio,
    primary_source_ratio, broken_evidence_links, open_question_count,
    evidence_assessment: assessmentFromUnknown(value.evidence_assessment, total_sources),
    claim_verification: verificationFromUnknown(value.claim_verification, total_claims),
  }
}

/** Only show pair-level verdicts if they reproduce the authenticated run's summary. */
export function claimChecksFromUnknown(
  value: unknown,
  report: PublicResearchReport | null,
  evaluation: ReportEvaluation | undefined,
): ClaimCheck[] | undefined {
  const check = evaluation?.claim_verification
  if (!Array.isArray(value) || !report || !check || !evaluation ||
    (check.status !== 'complete' && check.status !== 'partial') ||
    check.verified_pair_count !== value.length || check.claim_count !== report.claims.length ||
    report.evidence.length !== evaluation.total_sources ||
    (check.status === 'complete') !== (value.length === check.pair_count)) return undefined

  const sources = new Set(report.evidence.map((s) => s.id))
  if (sources.size !== report.evidence.length) return undefined
  const expected = new Map<string, Set<string>>()
  let pairCount = 0
  for (const claim of report.claims) {
    if (!claim.id || expected.has(claim.id)) return undefined
    const ids = new Set(claim.evidence_ids)
    if ([...ids].some((id) => !sources.has(id))) return undefined
    expected.set(claim.id, ids)
    pairCount += ids.size
  }
  if (pairCount !== check.pair_count) return undefined

  const rows: ClaimCheck[] = []
  const byClaim = new Map<string, Set<ClaimCheck['verdict']>>()
  for (const item of value) {
    if (!isRecord(item) || Object.keys(item).length !== 4) return undefined
    const { claim_id, evidence_id, verdict, has_exact_quote } = item
    if (typeof claim_id !== 'string' || typeof evidence_id !== 'string' ||
      typeof has_exact_quote !== 'boolean' || !expected.get(claim_id)?.delete(evidence_id) ||
      (verdict !== 'supports' && verdict !== 'contradicts' &&
        verdict !== 'insufficient' && verdict !== 'unverifiable') ||
      (!has_exact_quote && (verdict === 'supports' || verdict === 'contradicts'))) return undefined
    rows.push({ claim_id, evidence_id, verdict, has_exact_quote })
    const verdicts = byClaim.get(claim_id) ?? new Set<ClaimCheck['verdict']>()
    byClaim.set(claim_id, verdicts.add(verdict))
  }
  if (byClaim.size !== check.verified_claim_count) return undefined
  // Match the server's claim-level precedence, while retaining every
  // individual verdict and distinguishing a missing pair in the reader.
  const counts = { supports: 0, contradicts: 0, insufficient: 0, unverifiable: 0 }
  for (const claim of report.claims) {
    const votes = byClaim.get(claim.id)
    const top = (['contradicts', 'supports', 'insufficient'] as const).find(v => votes?.has(v))
    counts[top ?? 'unverifiable']++
  }
  if (counts.supports !== check.supported_claim_count || counts.contradicts !== check.contradicted_claim_count ||
    counts.insufficient !== check.insufficient_claim_count || counts.unverifiable !== check.unverifiable_claim_count)
    return undefined
  return rows
}

function startTime(value: unknown) {
  return typeof value === 'string' ? Date.parse(value) : NaN
}

// Keep only known operations and relative timing. Do not copy run identifiers,
// request text, URLs, source excerpts or provider diagnostics into saved traces.
function operationsFromUnknown(value: UnknownRecord, duration: number): RunOperation[] | undefined {
  if (!Array.isArray(value.operations) || !value.operations.length || value.operations.length > 200)
    return undefined
  const origin = isRecord(value.manifest) ? startTime(value.manifest.started_at) : NaN
  const operations: RunOperation[] = []
  for (const row of value.operations) {
    if (!isRecord(row)) return undefined
    const { operation, duration_ms, outcome } = row
    if (operation !== 'plan.create' && operation !== 'evidence.search' &&
      operation !== 'evidence.assess' && operation !== 'report.synthesize' && operation !== 'claim.verify')
      return undefined
    // The local archive already stores elapsed milliseconds. The stream and
    // PostgreSQL history supply an ISO timestamp for each operation instead.
    const start_ms = row.start_ms ?? startTime(row.started_at) - origin
    if (!isCount(start_ms) || !isCount(duration_ms) || start_ms + duration_ms > duration + 2 ||
      (outcome !== 'succeeded' && outcome !== 'failed')) return undefined
    operations.push({ operation, start_ms, duration_ms, outcome })
  }
  return operations.sort((a, b) => a.start_ms - b.start_ms)
}

export function metricsFromUnknown(value: unknown): RunMetrics | undefined {
  if (
    !isRecord(value) ||
    !isCount(value.duration_ms) ||
    !isRecord(value.stage_duration_ms) ||
    !isCount(value.event_count) ||
    !isCount(value.evidence_count) ||
    !isCount(value.claim_count) ||
    typeof value.model !== 'string' ||
    typeof value.mode !== 'string' ||
    !isRecord(value.usage)
  ) return undefined
  const usage = value.usage
  const { model_calls, priced_calls } = usage
  const hasCoverage = model_calls !== undefined || priced_calls !== undefined
  if (hasCoverage && (
    !isCount(model_calls) || !isCount(priced_calls) ||
    priced_calls > model_calls ||
    (usage.cost_usd != null) !== (model_calls > 0 && model_calls === priced_calls)
  )) return undefined
  if (
    !isCount(usage.input_tokens) ||
    !isCount(usage.output_tokens) ||
    !isCount(usage.total_tokens) ||
    !(usage.cost_usd == null || (isFiniteNumber(usage.cost_usd) && usage.cost_usd >= 0))
  ) return undefined
  const stageDuration = Object.fromEntries(
    Object.entries(value.stage_duration_ms).filter((entry): entry is [string, number] => isFiniteNumber(entry[1])),
  )
  return {
    duration_ms: value.duration_ms,
    operations: operationsFromUnknown(value, value.duration_ms),
    stage_duration_ms: stageDuration,
    event_count: value.event_count,
    evidence_count: value.evidence_count,
    claim_count: value.claim_count,
    model: value.model,
    mode: value.mode,
    usage: {
      input_tokens: usage.input_tokens,
      output_tokens: usage.output_tokens,
      total_tokens: usage.total_tokens,
      ...(hasCoverage ? { model_calls: model_calls as number, priced_calls: priced_calls as number } : {}),
      cost_usd: usage.cost_usd as number | null | undefined,
    },
  }
}

export function archiveEntryFromStoredRun(value: unknown): ResearchArchiveEntry | null {
  if (!isRecord(value) || value.status !== 'completed' || typeof value.id !== 'string') return null
  const inquiry = isRecord(value.inquiry) ? value.inquiry : null
  const report = publicReportFromUnknown(value.report)
  if (!inquiry || typeof inquiry.question !== 'string' || !report) return null
  const evaluation = evaluationFromUnknown(value.evaluation)
  return {
    id: value.id,
    runId: value.id,
    query: inquiry.question,
    report: report.markdown,
    sources: report.evidence,
    model: typeof value.model === 'string' ? value.model : 'unknown',
    createdAt: typeof value.created_at === 'string' ? value.created_at : report.completed_at,
    structuredReport: report,
    evaluation,
    claimChecks: claimChecksFromUnknown(value.claim_checks, report, evaluation),
    metrics: metricsFromUnknown(value.metrics),
  }
}

export function mergeArchiveEntries(
  localEntries: ResearchArchiveEntry[],
  remoteEntries: ResearchArchiveEntry[],
): ResearchArchiveEntry[] {
  const merged = new Map<string, ResearchArchiveEntry>()
  for (const item of [...remoteEntries, ...localEntries]) {
    const key = item.runId || item.id
    const existing = merged.get(key)
    merged.set(key, existing ? { ...item, ...existing } : item)
  }
  return [...merged.values()]
    .sort((left, right) => Date.parse(right.createdAt) - Date.parse(left.createdAt))
    .slice(0, 50)
}

export type SourceFilter = 'context' | 'all' | 'supports' | 'challenges' | 'primary'

export function filterSources(sources: Source[], filter: SourceFilter): Source[] {
  if (filter === 'all') return sources
  if (filter === 'primary') return sources.filter(source => source.is_primary)
  return sources.filter(source => source.relation === filter)
}

export function isStoredRunList(value: unknown): value is { items: StoredResearchRun[] } {
  return isRecord(value) && Array.isArray(value.items)
}
