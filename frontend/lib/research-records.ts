/** Runtime-safe adapters for streamed and persisted research records. */

import { excludedFromUnknown, isNoticeReadable, noticeCheckFromUnknown, noticeFromUnknown } from './notices'
import {
  ORIGINS,
  type ClaimVerdict,
  type CounterVerdict,
  type OperationName,
  type Origin,
  type RecordedRunTrace,
  type ReportTrack,
  type WebUsage,
} from './types'
import type {
  ClaimCheck,
  ClaimVerification,
  CorpusSearch,
  EvidenceAssessment,
  EvidencePassage,
  ModelUsage,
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
    supported_claim_count, contradicted_claim_count, insufficient_claim_count, unverifiable_claim_count,
    not_checked_claim_count } = value
  if (!isCount(verified_claim_count) || !isCount(pair_count) || !isCount(verified_pair_count) ||
      !isCount(supported_claim_count) || !isCount(contradicted_claim_count) ||
      !isCount(insufficient_claim_count) || !isCount(unverifiable_claim_count)) return undefined
  if (not_checked_claim_count !== undefined &&
    (!isCount(not_checked_claim_count) || not_checked_claim_count > unverifiable_claim_count)) return undefined
  const judged = supported_claim_count + contradicted_claim_count + insufficient_claim_count
  if (judged + unverifiable_claim_count !== total || judged > verified_claim_count ||
    verified_claim_count > total || verified_claim_count > verified_pair_count ||
    verified_pair_count > pair_count || (status === 'complete' && verified_pair_count !== pair_count) ||
    ((status === 'disabled' || status === 'unavailable') && verified_pair_count)) return undefined
  return { status, claim_count: total, verified_claim_count, pair_count, verified_pair_count,
    supported_claim_count, contradicted_claim_count, insufficient_claim_count, unverifiable_claim_count,
    ...(not_checked_claim_count === undefined ? {} : { not_checked_claim_count }) }
}

function originsFromUnknown(value: unknown): Origin[] {
  if (!Array.isArray(value)) return []
  return [...new Set(value)].filter((item): item is Origin => ORIGINS.includes(item))
}

const TRACK_STATUSES: readonly unknown[] = ['ok', 'empty', 'unavailable'] satisfies ReportTrack['status'][]

// Skip a row that cannot be read instead of presenting it as an empty track.
function tracksFromUnknown(value: unknown): ReportTrack[] {
  if (!Array.isArray(value)) return []
  const rows = new Map<Origin, ReportTrack>()
  for (const row of value) {
    if (!isRecord(row)) continue
    const [origin] = originsFromUnknown([row.origin])
    const { status, query_count, hit_count, opened_count, read_count, cited_count, used_count } = row
    if (!origin || rows.has(origin) || !TRACK_STATUSES.includes(status) || !isCount(query_count) ||
      !isCount(hit_count) || !isCount(opened_count) || !isCount(used_count)) continue
    rows.set(origin, { origin, status: status as ReportTrack['status'], query_count, hit_count, opened_count,
      ...(isCount(read_count) && read_count <= opened_count ? { read_count } : {}),
      ...(isCount(cited_count) && cited_count >= used_count ? { cited_count } : {}), used_count })
  }
  return [...rows.values()]
}

const RELATIONS: readonly unknown[] = ['supports', 'challenges', 'context'] satisfies Source['relation'][]

const CLAIM_VERDICTS: readonly unknown[] = [
  'supports', 'contradicts', 'insufficient', 'unverifiable', 'not_checked',
] satisfies ClaimVerdict[]

// An objection with an unreadable verdict must not pass for a checked one.
function counterVerdict(value: unknown): CounterVerdict | undefined {
  if (value === undefined || value === null) return undefined
  return value === 'supports' ? value : 'not_checked'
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
  const origins = originsFromUnknown(value.origins)
  const notice = noticeFromUnknown(value.notice)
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
    ...(origins.length ? { origins } : {}),
    ...(typeof value.cited === 'boolean' ? { cited: value.cited } : {}),
    ...(typeof value.used === 'boolean' ? { used: value.used } : {}),
    ...(typeof value.secondary === 'boolean' ? { secondary: value.secondary } : {}),
    ...(typeof value.read === 'boolean' ? { read: value.read } : {}),
    ...(notice ? { notice } : {}),
  }
}

// Copies named fields only. Private verbatim quotes of claims and counterevidence
// must never reach shares, exports or browser storage, even if a server sends them.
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
      const verdict = counterVerdict(counter.verdict)
      return [{
        summary: counter.summary,
        evidence_ids: counter.evidence_ids,
        impact: counter.impact as 'low' | 'medium' | 'high',
        ...(verdict ? { verdict } : {}),
      }]
    })
    return [{
      id: item.id,
      statement: item.statement,
      evidence_ids: item.evidence_ids,
      counter_evidence: counterEvidence,
      confidence: item.confidence as 'low' | 'medium' | 'high',
      uncertainty_notes: item.uncertainty_notes,
      ...(CLAIM_VERDICTS.includes(item.verdict) ? { verdict: item.verdict as ClaimVerdict } : {}),
      ...(item.caveat === 'equivalence_test' ? { caveat: 'equivalence_test' as const } : {}),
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
      ...(source.origins ? { origins: source.origins } : {}),
      ...(source.cited === undefined ? {} : { cited: source.cited }),
      ...(source.used === undefined ? {} : { used: source.used }),
      ...(source.secondary === undefined ? {} : { secondary: source.secondary }),
      ...(source.read === undefined ? {} : { read: source.read }),
      ...(source.notice ? { notice: source.notice } : {}),
    }]
  })

  const tracks = tracksFromUnknown(value.tracks)
  const excluded = excludedFromUnknown(value.excluded)
  const notices = noticeCheckFromUnknown(value.notices, excluded.complete &&
    value.evidence.every(item => !isRecord(item) || isNoticeReadable(item.notice)))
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
    ...(tracks.length ? { tracks } : {}),
    ...(excluded.works.length ? { excluded: excluded.works } : {}),
    ...(notices ? { notices } : {}),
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

// The list is typed as complete, so a new operation name cannot be forgotten here.
const OPERATIONS: Record<OperationName, true> = {
  'plan.create': true,
  'evidence.search': true,
  'evidence.open': true,
  'works.screen': true,
  'evidence.read': true,
  'evidence.reread': true,
  'evidence.gaps': true,
  'claims.compose': true,
  'claims.units': true,
  'claim.verify': true,
  'claims.repair': true,
  'report.write': true,
  'evidence.assess': true,
  'report.synthesize': true,
}
const isOperation = (value: unknown): value is OperationName =>
  typeof value === 'string' && Object.hasOwn(OPERATIONS, value)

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
    // A newer server may measure more steps. Those must not hide the known ones.
    if (typeof operation === 'string' && !isOperation(operation)) continue
    if (!isOperation(operation)) return undefined
    // The local archive already stores elapsed milliseconds. The stream and
    // PostgreSQL history supply an ISO timestamp for each operation instead.
    const start_ms = row.start_ms ?? startTime(row.started_at) - origin
    if (!isCount(start_ms) || !isCount(duration_ms) || start_ms + duration_ms > duration + 2 ||
      (outcome !== 'succeeded' && outcome !== 'failed')) return undefined
    operations.push({ operation, start_ms, duration_ms, outcome })
  }
  return operations.length ? operations.sort((a, b) => a.start_ms - b.start_ms) : undefined
}

function usageFromUnknown(value: unknown): ModelUsage | undefined {
  if (!isRecord(value)) return undefined
  const { input_tokens, output_tokens, total_tokens, model_calls, priced_calls, cost_usd } = value
  const hasCoverage = model_calls !== undefined || priced_calls !== undefined
  if (hasCoverage && (
    !isCount(model_calls) || !isCount(priced_calls) ||
    priced_calls > model_calls ||
    (cost_usd != null) !== (model_calls > 0 && model_calls === priced_calls)
  )) return undefined
  if (
    !isCount(input_tokens) ||
    !isCount(output_tokens) ||
    !isCount(total_tokens) ||
    !(cost_usd == null || (isFiniteNumber(cost_usd) && cost_usd >= 0))
  ) return undefined
  return {
    input_tokens,
    output_tokens,
    total_tokens,
    ...(hasCoverage ? { model_calls: model_calls as number, priced_calls: priced_calls as number } : {}),
    cost_usd: cost_usd as number | null | undefined,
  }
}

// Embeddings are already included in the total. Drop a breakdown that cannot be part of it.
function embeddingUsageFromUnknown(value: unknown, total: ModelUsage): ModelUsage | undefined {
  const part = usageFromUnknown(value)
  if (!part) return undefined
  const within = (['input_tokens', 'output_tokens', 'total_tokens', 'model_calls', 'priced_calls'] as const)
    .every(key => part[key] === undefined || total[key] === undefined || part[key] <= total[key])
  // Allow for floating-point rounding when a sum consists of embeddings only.
  const affordable = part.cost_usd == null || total.cost_usd == null ||
    part.cost_usd <= total.cost_usd * (1 + 1e-9)
  return within && affordable ? part : undefined
}

const WEB_COUNTS = ['search_calls', 'extract_calls', 'fallback_searches', 'failed_calls',
  'urls_requested', 'urls_extracted', 'unreported_calls'] as const

function webUsageFromUnknown(value: unknown): WebUsage | undefined {
  if (!isRecord(value) || !isFiniteNumber(value.credits) || value.credits < 0 ||
    !WEB_COUNTS.every(key => isCount(value[key]))) return undefined
  const counts = Object.fromEntries(WEB_COUNTS.map(key => [key, value[key]]))
  return { ...counts, credits: value.credits } as WebUsage
}

const CORPUS_SEARCHES = new Map<unknown, CorpusSearch>([
  ['lexical-only', 'words'],
  ['e5-614241f622-passage-512-7cd55dea-v1', 'local-vectors'],
  ['openrouter-intfloat-multilingual-e5-large-1024-7cd55dea-v1', 'openrouter-vectors'],
])

// Translate the known artifact versions and keep nothing else from the manifest.
function corpusSearchFromUnknown(value: UnknownRecord): CorpusSearch | undefined {
  // The local archive already stores the translated value.
  const saved = [...CORPUS_SEARCHES.values()].find(search => search === value.corpus_search)
  if (saved) return saved
  if (!isRecord(value.manifest) || !Array.isArray(value.manifest.artifacts)) return undefined
  const matches = value.manifest.artifacts.filter(
    (item): item is UnknownRecord => isRecord(item) && item.name === 'local-corpus-vectors',
  )
  return matches.length === 1 ? CORPUS_SEARCHES.get(matches[0].version) : undefined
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
    typeof value.mode !== 'string'
  ) return undefined
  const usage = usageFromUnknown(value.usage)
  if (!usage) return undefined
  const embedding = embeddingUsageFromUnknown(value.embedding_usage, usage)
  const web = webUsageFromUnknown(value.web_usage)
  const search = corpusSearchFromUnknown(value)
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
    usage,
    ...(embedding ? { embedding_usage: embedding } : {}),
    ...(web ? { web_usage: web } : {}),
    ...(search ? { corpus_search: search } : {}),
  }
}

function countsFromUnknown<K extends string>(value: unknown, keys: readonly K[]): Record<K, number> | undefined {
  if (!isRecord(value) || !keys.every(key => isCount(value[key]))) return undefined
  return Object.fromEntries(keys.map(key => [key, value[key]])) as Record<K, number>
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.trim() !== ''
}

/** Map every row, or return undefined if one of them is invalid. */
function allRows<T>(value: unknown, read: (row: UnknownRecord) => T | undefined): T[] | undefined {
  if (!Array.isArray(value)) return undefined
  const rows = value.map(row => isRecord(row) ? read(row) : undefined)
  return rows.includes(undefined) ? undefined : rows as T[]
}

/**
 * Read lib/recorded-run.json. A damaged recording gives undefined as a whole,
 * because evidence with silent gaps would claim more than was measured.
 */
export function recordedRunFromUnknown(value: unknown): RecordedRunTrace | undefined {
  if (!isRecord(value) || !isText(value.recordedAt) || !Number.isFinite(Date.parse(value.recordedAt)) ||
    !isText(value.question) || !isText(value.graph) ||
    !isRecord(value.sourceUse) || !isRecord(value.encoders)) return undefined
  const { recordedAt, question, graph } = value
  const metrics = metricsFromUnknown(value.metrics)
  const evaluation = evaluationFromUnknown(value.evaluation)
  const scope = countsFromUnknown(value.scope, ['catalog', 'abstracts', 'notes'])
  const tracks = tracksFromUnknown(value.tracks)
  const { used, minimum } = value.sourceUse
  const { abstracts, notes } = value.encoders
  const isEncoder = (item: unknown): item is string | null => item === null || isText(item)
  const models = allRows(value.models, ({ alias, id, name }) =>
    isText(alias) && isText(id) && isText(name) ? { alias, id, name } : undefined)
  const searches = allRows(value.searches, row => {
    const [origin] = originsFromUnknown([row.origin])
    const counts = countsFromUnknown(row, ['round', 'hits', 'leads'])
    if (!origin || !counts || !RELATIONS.includes(row.relation) ||
      typeof row.failed !== 'boolean') return undefined
    return { origin, relation: row.relation as NonNullable<Source['relation']>,
      failed: row.failed, ...counts }
  })
  const rounds = allRows(value.rounds, row => {
    const counts = countsFromUnknown(row, ['round', 'leads', 'opened', 'followUps'])
    const { gaps, gapReviewFailed: failed } = row
    if (!counts || (gaps !== undefined && !isCount(gaps)) ||
      (failed !== undefined && typeof failed !== 'boolean')) return undefined
    // A failed review cannot have found a gap, and a successful one always has a count.
    if (failed ? gaps : failed === false && gaps === undefined) return undefined
    return { ...counts, ...(gaps === undefined || failed ? {} : { gaps }),
      ...(failed === undefined ? {} : { gapReviewFailed: failed }) }
  })
  const sources = allRows(value.sources, row => {
    const source = sourceFromUnknown(row)
    if (!source?.id || !source.origins || source.used === undefined || (source.used && source.cited === false) ||
      (row.passage !== undefined && !source.passage)) return undefined
    const { id, title, url, origins, cited, used, secondary, read, passage } = source
    return { id, title, url, origins, used, ...(cited === undefined ? {} : { cited }),
      ...(secondary === undefined ? {} : { secondary }), ...(read === undefined ? {} : { read }),
      ...(passage ? { passage } : {}) }
  })
  const known = new Set(sources?.map(source => source.id))
  const claims = allRows(value.claims, row => {
    const verdicts = row.counterVerdicts ?? undefined
    const pairs = allRows(row.pairs, ({ source, verdict, bound }) =>
      isText(source) && known.has(source) && CLAIM_VERDICTS.includes(verdict) && typeof bound === 'boolean'
        ? { source, verdict: verdict as ClaimVerdict, bound }
        : undefined)
    if (!isText(row.id) || !pairs || !CLAIM_VERDICTS.includes(row.verdict) ||
      !isStringArray(row.counter) || !row.counter.every(id => known.has(id)) ||
      (verdicts !== undefined && (!isRecord(verdicts) || !Object.entries(verdicts).every(([id, verdict]) =>
        (row.counter as string[]).includes(id) && (verdict === 'supports' || verdict === 'not_checked')))) ||
      (row.statement !== undefined && !isText(row.statement))) return undefined
    return { id: row.id, verdict: row.verdict as ClaimVerdict, pairs, counter: row.counter,
      ...(verdicts ? { counterVerdicts: { ...verdicts } as Record<string, CounterVerdict> } : {}),
      ...(row.statement === undefined ? {} : { statement: row.statement }) }
  })
  if (!metrics?.operations || !evaluation?.claim_verification || !scope || !models?.length || !searches ||
    !rounds || !sources || known.size !== sources.length || !claims ||
    !Array.isArray(value.tracks) || !tracks.length || tracks.length !== value.tracks.length ||
    !isCount(used) || used !== sources.filter(source => source.used).length ||
    !isFiniteNumber(minimum) || minimum < 0 || minimum > 1 ||
    !isEncoder(abstracts) || !isEncoder(notes)) return undefined
  // Without verification, no claim may look checked.
  if (evaluation.claim_verification.status === 'disabled' && claims.some(claim =>
    claim.verdict !== 'not_checked' || claim.counter.some(id => claim.counterVerdicts?.[id] !== 'not_checked') ||
    claim.pairs.some(pair => pair.verdict !== 'not_checked' || pair.bound))) return undefined
  return { recordedAt, question, graph, metrics, evaluation, sourceUse: { used, minimum }, models, scope,
    encoders: { abstracts, notes }, tracks, searches, rounds, sources, claims }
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
