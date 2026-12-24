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

export type ResearchStage = 'inquiry' | 'planning' | 'evidence' | 'review' | 'synthesis'
export type ResearchMode = 'quick' | 'balanced' | 'thorough'

export interface SearchUnit {
  id: string
  query: string
  challenge: boolean
  failed?: boolean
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
}

export interface ResearchEventData {
  run_id?: string
  query?: string
  unit_id?: string
  relation?: Source['relation']
  evidence?: DiscoveredEvidence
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
    | 'evidence.discovered'
    | 'evidence.search.failed'
    | 'evidence.review.started'
    | 'synthesis.started'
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

export interface CounterEvidence {
  summary: string
  evidence_ids: string[]
  impact: Confidence
}

export interface PublicClaim {
  id: string
  statement: string
  evidence_ids: string[]
  counter_evidence: CounterEvidence[]
  confidence: Confidence
  uncertainty_notes: string[]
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
}

export interface RunOperation {
  operation: 'plan.create' | 'evidence.search' | 'evidence.assess' | 'report.synthesize' | 'claim.verify'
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

export interface RunMetrics {
  duration_ms: number
  stage_duration_ms: Record<string, number>
  event_count: number
  evidence_count: number
  claim_count: number
  model: string
  mode: string
  usage: ModelUsage
  operations?: RunOperation[]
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
