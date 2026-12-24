/** Shared Abundance research-domain types. */

export interface ResearchMessageRecord {
  role: 'user' | 'agent'
  content: string
  runId?: string
  report?: PublicResearchReport
  claimChecks?: ClaimCheck[]
  evaluation?: ReportEvaluation
  metrics?: RunMetrics
}

/** In order. A run may return once from review to evidence. Older runs end with synthesis. */
export const RESEARCH_STAGES = [
  'inquiry',
  'planning',
  'evidence',
  'review',
  'synthesis',
  'verification',
  'report',
] as const
export type ResearchStage = (typeof RESEARCH_STAGES)[number]
export type ResearchMode = 'quick' | 'balanced' | 'thorough'

/** Search track that found a work. The cited text may come from another track. */
export const ORIGINS = ['catalog', 'passages', 'web'] as const
export type Origin = (typeof ORIGINS)[number]

export const PUBLICATION_STATUSES = [
  'retracted', 'expression_of_concern', 'corrected', 'reinstated', 'unclear',
] as const
export type PublicationStatus = (typeof PUBLICATION_STATUSES)[number]

/** A public notice about a work. It comes from a list or from the opened page. */
export interface PublicationNotice {
  status: PublicationStatus
  source: 'retraction_watch' | 'page'
  /** YYYY-MM-DD */
  date?: string
  /** Always a safely encoded https://doi.org/ link to the notice. */
  url?: string
  /** The notice may belong to another work. Never call the work retracted then. */
  uncertain?: true
}

/** Missing in older data, which makes no statement at all. Unavailable never means "no notice". */
export interface NoticeCheck {
  available: boolean
  /** State of the list, YYYY-MM-DD */
  as_of?: string
}

/** A certainly retracted work that the run found and left out. */
export interface ExcludedWork {
  title: string
  url?: string
  origins: Origin[]
  notice: PublicationNotice
  /** Set if evidence.discovered already announced this work. Remove that source then. */
  evidence_id?: string
}

/** What one track contributed to a finished run. Counts never include research text. */
export interface ReportTrack {
  origin: Origin
  status: 'ok' | 'empty' | 'unavailable'
  query_count: number
  hit_count: number
  opened_count: number
  /** The part of the opened works that a model evaluated. Missing means unknown. */
  read_count?: number
  /** Works that any published claim or objection cites. Missing means unknown. */
  cited_count?: number
  /** The part of them that a confirmed claim or objection relies on. */
  used_count: number
}

export interface SearchUnit {
  id: string
  query: string
  challenge: boolean
  failed?: boolean
  origin?: Origin
  round?: number
}

/** Location in the retrieval corpus. Offsets do not refer to the original publication. */
export interface EvidencePassage {
  text_basis: 'abstract' | 'paraphrase'
  document_id: string
  /** Unicode code point positions with an exclusive end. */
  start: number
  end: number
}

export interface Source {
  id?: string
  title: string
  url: string
  relation?: 'supports' | 'challenges' | 'context'
  source_kind?: 'primary' | 'secondary' | 'academic' | 'news' | 'other'
  is_primary?: boolean
  published_at?: string | null
  passage?: EvidencePassage
  /** First finder first. Missing in runs before the joint search. */
  origins?: Origin[]
  /** A claim or objection links to it, whatever its verdict. */
  cited?: boolean
  /** A confirmed claim or objection relies on it. */
  used?: boolean
  /** It reports on the work of others. Missing means unknown. */
  secondary?: boolean
  /** False if the source was found but never evaluated. Missing means unknown. */
  read?: boolean
  notice?: PublicationNotice
}

export interface DiscoveredEvidence {
  id: string
  title: string
  url: string
  relation: 'supports' | 'challenges' | 'context'
  source_kind: 'primary' | 'secondary' | 'academic' | 'news' | 'other'
  is_primary: boolean
  published_at?: string | null
  passage?: EvidencePassage
  origins?: Origin[]
  /** A claim or objection links to it, whatever its verdict. */
  cited?: boolean
  /** A confirmed claim or objection relies on it. */
  used?: boolean
  /** It reports on the work of others. Missing means unknown. */
  secondary?: boolean
  /** False if the source was found but never evaluated. Missing means unknown. */
  read?: boolean
  notice?: PublicationNotice
}

export interface ResearchEventData {
  run_id?: string
  query?: string
  unit_id?: string
  relation?: Source['relation']
  origin?: Origin
  round?: number
  hit_count?: number
  lead_count?: number
  opened_count?: number
  /** Missing if the review failed or did not run. Then nothing is known about gaps. */
  gap_count?: number
  /** Missing if no review ran, or if an older server does not report it. */
  gap_review_failed?: boolean
  follow_up_count?: number
  evidence?: DiscoveredEvidence
  /** Only in evidence.excluded. */
  works?: ExcludedWork[]
  content?: string
  code?: string
  correlation_id?: string
  evidence_count?: number
  claim_count?: number
  unit_count?: number
  plan?: unknown
  report?: unknown
  claim_checks?: unknown
  evaluation?: unknown
  metrics?: unknown
}

export interface ResearchEvent {
  type:
    | 'run.accepted'
    | 'run.completed'
    | 'run.metrics'
    | 'run.failed'
    | 'inquiry.scoping'
    | 'plan.created'
    | 'evidence.collection.started'
    | 'evidence.search.started'
    | 'evidence.search.completed'
    | 'evidence.search.failed'
    | 'evidence.opening.completed'
    | 'evidence.discovered'
    | 'evidence.excluded'
    | 'evidence.review.started'
    | 'review.completed'
    | 'synthesis.started'
    | 'claim.verification.started'
    | 'claim.verification.completed'
    | 'report.writing.started'
    | 'report.completed'
  stage?: ResearchStage
  message?: string
  data?: ResearchEventData
  timestamp?: string
}

export interface SessionData {
  authenticated: boolean
}

export interface ResearchArchiveEntry {
  id: string
  runId?: string
  query: string
  report: string
  sources: Source[]
  model: string
  createdAt: string
  structuredReport?: PublicResearchReport
  claimChecks?: ClaimCheck[]
  evaluation?: ReportEvaluation
  metrics?: RunMetrics
}

export type Confidence = 'low' | 'medium' | 'high'

/** Objections that failed their check are never published. */
export type CounterVerdict = Extract<ClaimVerdict, 'supports' | 'not_checked'>

export interface CounterEvidence {
  summary: string
  evidence_ids: string[]
  impact: Confidence
  /** Missing in reports from before objections carried a verdict. */
  verdict?: CounterVerdict
}

/** `not_checked` marks a technical failure and is never a judgement about the claim. */
export type ClaimVerdict = 'supports' | 'contradicts' | 'insufficient' | 'unverifiable' | 'not_checked'

/**
 * How to read a claim that denies an effect and mentions an equivalence test. It does not say whether the
 * test succeeded or which margin it used. The full text is always part of `uncertainty_notes`.
 */
export type ClaimCaveat = 'equivalence_test'

export interface PublicClaim {
  id: string
  statement: string
  evidence_ids: string[]
  counter_evidence: CounterEvidence[]
  confidence: Confidence
  uncertainty_notes: string[]
  /** Missing if the run did not verify claims or predates published verdicts. */
  verdict?: ClaimVerdict
  /** Independent of the verdict. Missing in older reports. */
  caveat?: ClaimCaveat
}

export interface OpenQuestion {
  question: string
  why_it_matters: string
  suggested_next_step?: string | null
}

export interface PublicResearchReport {
  inquiry_id: string
  title: string
  summary: string
  confidence: Confidence
  claims: PublicClaim[]
  evidence: DiscoveredEvidence[]
  open_questions: OpenQuestion[]
  tracks?: ReportTrack[]
  /** Certainly retracted works that no claim may rest on. */
  excluded?: ExcludedWork[]
  notices?: NoticeCheck
  markdown: string
  completed_at: string
}

export interface ReportEvaluation {
  total_claims: number
  total_sources: number
  claim_evidence_coverage: number
  challenged_claim_ratio: number
  primary_source_ratio: number
  broken_evidence_links: number
  open_question_count: number
  evidence_assessment?: EvidenceAssessment
  claim_verification?: ClaimVerification
}

export type ReviewStatus = 'disabled' | 'unavailable' | 'partial' | 'complete'

/** Private workspace only. Never copy verdicts to a share, public report, export or browser history. */
export interface ClaimCheck {
  claim_id: string
  evidence_id: string
  verdict: 'supports' | 'contradicts' | 'insufficient' | 'unverifiable'
  has_exact_quote: boolean
}

export interface EvidenceAssessment {
  status: ReviewStatus
  evidence_count: number
  assessed_count: number
}

export interface ClaimVerification {
  status: ReviewStatus
  claim_count: number
  verified_claim_count: number
  verified_pair_count: number
  pair_count: number
  supported_claim_count: number
  contradicted_claim_count: number
  insufficient_claim_count: number
  unverifiable_claim_count: number
  /** Part of unverifiable_claim_count for which no verifier answered. */
  not_checked_claim_count?: number
}

export type OperationName =
  | 'plan.create'
  | 'evidence.search'
  | 'evidence.open'
  | 'works.screen'
  | 'evidence.read'
  | 'evidence.reread'
  | 'evidence.gaps'
  | 'claims.compose'
  | 'claims.units'
  | 'claim.verify'
  | 'claims.repair'
  | 'report.write'
  // Only in runs before the joint search.
  | 'evidence.assess'
  | 'report.synthesize'

export interface RunOperation {
  operation: OperationName
  start_ms: number
  duration_ms: number
  outcome: 'succeeded' | 'failed'
}

export interface ModelUsage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  model_calls?: number
  priced_calls?: number
  cost_usd?: number | null
}

/** Web provider usage. The credits are incomplete if calls did not report them. */
export interface WebUsage {
  search_calls: number
  extract_calls: number
  fallback_searches: number
  failed_calls: number
  urls_requested: number
  urls_extracted: number
  credits: number
  unreported_calls: number
}

/** Search recorded for the evidence corpus, as opposed to the configured one. */
export type CorpusSearch = 'words' | 'local-vectors' | 'openrouter-vectors'

export interface RunMetrics {
  duration_ms: number
  stage_duration_ms: Record<string, number>
  event_count: number
  evidence_count: number
  claim_count: number
  model: string
  mode: string
  usage: ModelUsage
  /** Part of usage, never an addition to it. */
  embedding_usage?: ModelUsage
  /** Billed in credits, never part of cost_usd. */
  web_usage?: WebUsage
  corpus_search?: CorpusSearch
  operations?: RunOperation[]
}

/**
 * One measured run for the public insight, written by backend/evals/record_run.py.
 * The question is a fixed public test case, never one from a user. The file has no
 * quotes, summary, error text or internal identifiers.
 */
export interface RecordedRunTrace {
  recordedAt: string
  question: string
  graph: string
  metrics: RunMetrics
  evaluation: ReportEvaluation
  sourceUse: { used: number; minimum: number }
  /** Names for readers, in the order in which the run used them first. */
  models: { alias: string; id: string; name: string }[]
  /** Documents that the local tracks could search. */
  scope: { catalog: number; abstracts: number; notes: number }
  /** Active embedding models, or null if a corpus used word search or was absent. */
  encoders: { abstracts: string | null; notes: string | null }
  tracks: ReportTrack[]
  searches: {
    origin: Origin
    round: number
    relation: NonNullable<Source['relation']>
    hits: number
    leads: number
    failed: boolean
  }[]
  rounds: {
    round: number
    leads: number
    opened: number
    /** Missing if the gap review failed or did not run. */
    gaps?: number
    followUps: number
    /** Missing if no gap review ran, and in older recordings. */
    gapReviewFailed?: boolean
  }[]
  sources: {
    id: string
    title: string
    url: string
    origins: Origin[]
    cited?: boolean
    used: boolean
    secondary?: boolean
    read?: boolean
    passage?: EvidencePassage
  }[]
  claims: {
    id: string
    verdict: ClaimVerdict
    /** Only after an editor has reviewed the sentences. */
    statement?: string
    /** `bound` means that the verdict rests on a verbatim passage of the source. */
    pairs: { source: string; verdict: ClaimVerdict; bound: boolean }[]
    /** Sources of objections. See counterVerdicts for whether they were checked. */
    counter: string[]
    /** By source ID from `counter`. Missing in recordings that only contain checked objections. */
    counterVerdicts?: Record<string, CounterVerdict>
  }[]
}

export interface StoredResearchRun {
  id: string
  inquiry: { question?: string }
  model: string
  mode: string
  status: string
  report?: PublicResearchReport | null
  claim_checks?: ClaimCheck[] | null
  evaluation?: ReportEvaluation | null
  metrics?: RunMetrics | null
  created_at: string
  completed_at?: string | null
}

export { MODEL_DISPLAY_NAMES } from './model-catalog'
