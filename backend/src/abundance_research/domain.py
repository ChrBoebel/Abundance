"""Domain models that define Abundance independently of its graph runtime."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema


class ResearchMode(str, Enum):
    """User-facing research depth profiles."""

    QUICK = "quick"
    BALANCED = "balanced"
    THOROUGH = "thorough"


class Confidence(str, Enum):
    """Calibrated confidence attached to a claim or report."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SourceKind(str, Enum):
    """Broad source categories used during evidence assessment."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    ACADEMIC = "academic"
    NEWS = "news"
    OTHER = "other"


class EvidenceRelation(str, Enum):
    """How an evidence record relates to the question being investigated."""

    SUPPORTS = "supports"
    CHALLENGES = "challenges"
    CONTEXT = "context"


class Origin(str, Enum):
    """Search track that found a work. The cited text may come from another track."""

    CATALOG = "catalog"
    PASSAGES = "passages"
    WEB = "web"


class TrackStatus(str, Enum):
    """What one search track contributed to a finished run."""

    OK = "ok"
    EMPTY = "empty"
    UNAVAILABLE = "unavailable"


class AssessedEvidenceRelation(str, Enum):
    """Semantically assessed relationship independent of retrieval intent."""

    SUPPORTS = "supports"
    CHALLENGES = "challenges"
    CONTEXT = "context"
    IRRELEVANT = "irrelevant"


class AssessmentStatus(str, Enum):
    """Completeness state for reading and assessing the admitted works."""

    DISABLED = "disabled"
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class ClaimVerificationVerdict(str, Enum):
    """Whether one admitted evidence record establishes a report claim."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    INSUFFICIENT = "insufficient"
    UNVERIFIABLE = "unverifiable"


class ClaimVerdict(str, Enum):
    """Published result for one claim. A technical failure is never a verdict."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    INSUFFICIENT = "insufficient"
    UNVERIFIABLE = "unverifiable"
    NOT_CHECKED = "not_checked"


class VerificationStatus(str, Enum):
    """Completeness state for one claim-verification pass."""

    DISABLED = "disabled"
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class PublicationStatus(str, Enum):
    """What a publisher announced about a work after it appeared."""

    RETRACTED = "retracted"
    EXPRESSION_OF_CONCERN = "expression_of_concern"
    CORRECTED = "corrected"
    REINSTATED = "reinstated"
    # A notice exists, but it may belong to another work under the same DOI.
    UNCLEAR = "unclear"


class NoticeSource(str, Enum):
    """Where a notice comes from."""

    REGISTRY = "retraction_watch"
    # The page or title of the work itself carries the mark.
    PAGE = "page"


class PublicationNotice(BaseModel):
    """One known notice about a work. Without one, nothing is known, not all is well."""

    status: PublicationStatus
    source: NoticeSource
    date: str | None = None
    # The link to the notice itself, not to the work.
    url: str | None = None
    uncertain: bool = False

    @property
    def excludes(self) -> bool:
        """Tell whether the work can no longer serve as a finding."""
        return self.status is PublicationStatus.RETRACTED and not self.uncertain

    def public(self) -> dict[str, Any]:
        """Leave out empty fields and a doubt that does not exist."""
        payload = self.model_dump(mode="json", exclude_none=True)
        return payload if self.uncertain else {k: v for k, v in payload.items() if k != "uncertain"}


class NoticeCheck(BaseModel):
    """Whether notices could be looked up, and the date of the list."""

    available: bool
    as_of: str | None = None

    def public(self) -> dict[str, Any]:
        """Leave out the date if there is no list."""
        return self.model_dump(mode="json", exclude_none=True)


class Inquiry(BaseModel):
    """A research question together with explicit scope constraints."""

    id: str = Field(default_factory=lambda: f"inq-{uuid4().hex}")
    question: str = Field(min_length=3, max_length=8000)
    language: str | None = None
    timeframe: str | None = None
    geography: str | None = None
    preferred_source_kinds: list[SourceKind] = Field(default_factory=list)
    mode: ResearchMode = ResearchMode.BALANCED


class ResearchFacet(BaseModel):
    """One part of the question, with a search query in the language of each track."""

    id: str = Field(default_factory=lambda: f"facet-{uuid4().hex}")
    question: str = Field(min_length=3, max_length=500)
    relation: EvidenceRelation = EvidenceRelation.CONTEXT
    queries: dict[Origin, str] = Field(default_factory=dict)


class ResearchPlan(BaseModel):
    """An inspectable plan for answering an inquiry."""

    inquiry_id: str
    objective: str
    research_questions: list[str] = Field(default_factory=list)
    falsification_questions: list[str] = Field(default_factory=list)
    source_strategy: list[str] = Field(default_factory=list)
    completion_criteria: list[str] = Field(default_factory=list)
    facets: list[ResearchFacet] = Field(default_factory=list)


class ResearchUnit(BaseModel):
    """One policy-approved query for one search track."""

    id: str = Field(default_factory=lambda: f"unit-{uuid4().hex}")
    question: str = Field(min_length=3, max_length=500)
    purpose: str = Field(min_length=3, max_length=500)
    relation: EvidenceRelation = EvidenceRelation.CONTEXT
    priority: int = Field(default=0, ge=0, le=100)
    origin: Origin = Origin.WEB
    facet_id: str = ""
    round: int = Field(default=1, ge=1, le=2)
    # The facet in the language of the inquiry. `question` is the query itself.
    intent: str = Field(default="", max_length=500)


class Lead(BaseModel):
    """A work found locally whose text may not leave this machine.

    The model rejects unknown fields and has none for text. Only bibliographic
    metadata can therefore reach the web agent, a model or an event.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=8)
    year: int | None = Field(default=None, ge=1000, le=2100)
    doi: str | None = Field(default=None, max_length=300)
    urls: list[str] = Field(default_factory=list, max_length=3)
    origins: list[Origin] = Field(min_length=1)
    unit_id: str
    question: str = Field(min_length=3, max_length=500)


class ExcludedWork(BaseModel):
    """A retracted work that a search found and that no claim may use."""

    # Private name of the work within the run.
    key: str
    title: str
    url: str | None = None
    origins: list[Origin] = Field(default_factory=list)
    notice: PublicationNotice
    # Set if the source was already announced and read before the notice was found.
    evidence_id: str | None = None

    def public(self) -> dict[str, Any]:
        """Name the work and its notice."""
        return {
            "title": self.title,
            **({"url": self.url} if self.url else {}),
            "origins": [origin.value for origin in self.origins],
            "notice": self.notice.public(),
            **({"evidence_id": self.evidence_id} if self.evidence_id else {}),
        }


class SourceAssessment(BaseModel):
    """Quality signals associated with a source."""

    source_kind: SourceKind = SourceKind.OTHER
    credibility: Confidence = Confidence.MEDIUM
    relevance: Confidence = Confidence.MEDIUM
    is_primary: bool = False
    limitations: list[str] = Field(default_factory=list)


class EvidenceRecord(BaseModel):
    """A normalized source excerpt that can support or challenge claims."""

    id: str = Field(default_factory=lambda: f"ev-{uuid4().hex}")
    title: str = Field(min_length=1, max_length=500)
    url: str = Field(min_length=8, max_length=4000)
    excerpt: str = Field(min_length=1, max_length=50000)
    relation: EvidenceRelation = EvidenceRelation.CONTEXT
    research_unit_id: str | None = None
    published_at: datetime | None = None
    assessment: SourceAssessment = Field(default_factory=SourceAssessment)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # First finder first. The graph fills both fields for simple adapters.
    origins: list[Origin] = Field(default_factory=list)
    work_key: str = ""
    # A press or summary page about research by others, as judged by the reader.
    # None means that no reader judged it. It never raises a source's standing.
    secondary: bool | None = None
    # Whether a reader evaluated the text. False if every attempt failed, so that
    # an opened source is never presented as a read one. None in older reports.
    read: bool | None = None
    notice: PublicationNotice | None = None

    @property
    def text_basis(self) -> str | None:
        """Return what a corpus passage was taken from, if its adapter declared it."""
        value = self.metadata.get("text_basis")
        return value if value in {"abstract", "paraphrase"} else None

    @property
    def partial(self) -> bool:
        """Tell whether only an abstract or a short part of the work was available."""
        return self.metadata.get("partial") is True

    @property
    def source_host(self) -> str:
        """Group common host aliases for diversity checks, ignoring malformed URLs."""
        try:
            host = urlsplit(self.url).hostname
        except ValueError:
            return ""
        return (host or "").casefold().rstrip(".").removeprefix("www.")


class TrackResult(BaseModel):
    """Citable text and bibliographic leads from one search."""

    evidence: list[EvidenceRecord] = Field(default_factory=list)
    leads: list[Lead] = Field(default_factory=list)


class EvidenceAssessment(BaseModel):
    """Bound semantic assessment of one admitted evidence record."""

    evidence_id: str
    relation: AssessedEvidenceRelation
    relevance: Confidence
    source_kind: SourceKind
    is_primary: bool
    quote: str | None = Field(default=None, max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=10)
    confidence: Confidence = Confidence.MEDIUM
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    assessor_version: str = Field(min_length=1, max_length=120)


class EvidenceAssessmentSummary(BaseModel):
    """Privacy-safe aggregate emitted by the review stage."""

    status: AssessmentStatus
    evidence_count: int = Field(default=0, ge=0)
    assessed_count: int = Field(default=0, ge=0)
    coverage_ratio: float = Field(default=0.0, ge=0, le=1)
    relation_disagreement_count: int = Field(default=0, ge=0)
    irrelevant_count: int = Field(default=0, ge=0)
    duplicate_content_count: int = Field(default=0, ge=0)
    primary_status_disagreement_count: int = Field(default=0, ge=0)
    exact_quote_ratio: float = Field(default=0.0, ge=0, le=1)
    failure_code: str | None = Field(default=None, max_length=120)


class FindingKind(str, Enum):
    """What a finding tells about a study."""

    RESULT = "result"
    # A forecast or an estimate of an effect. It never stands for the measured one.
    EXPECTATION = "expectation"
    DESIGN = "design"
    LIMIT = "limit"
    IDENTITY = "identity"


class Finding(BaseModel):
    """One observation from one work, bound to a verbatim passage."""

    id: str = Field(default_factory=lambda: f"finding-{uuid4().hex}")
    evidence_id: str
    statement: str = Field(min_length=3, max_length=1000)
    quote: str = Field(min_length=1, max_length=2000)
    relation: EvidenceRelation = EvidenceRelation.CONTEXT
    # The question of the run that it answers. Empty if the reader named none.
    question: str = ""
    kind: FindingKind = FindingKind.RESULT
    # False if the source passes on what others found. None was not judged.
    own: bool | None = None
    # Whether it covers only a part of the study's sample.
    subgroup: bool = False
    # Number of the open point that it answers in a second reading. 0 is none.
    settles: int = Field(default=0, ge=0)


class WorkReading(BaseModel):
    """What the reading agent took from one work."""

    assessment: EvidenceAssessment
    # Two readings of the same work can add up.
    findings: list[Finding] = Field(default_factory=list, max_length=10)
    # Whether the page mainly passes on research by others. None was not judged.
    secondary: bool | None = None
    # Proposed findings that were not accepted, counted by reason.
    dropped: dict[str, int] = Field(default_factory=dict)
    # Findings that lost a qualifier the source never uses.
    weakened: int = Field(default=0, ge=0)


class CounterEvidence(BaseModel):
    """Evidence or reasoning that challenges a claim."""

    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    impact: Confidence = Confidence.MEDIUM
    # Private verbatim passages by evidence ID, removed from public reports.
    quotes: SkipJsonSchema[dict[str, str]] = Field(default_factory=dict)
    # Private: the finding concerns another group, setting or form of the
    # intervention. The report states this as a note on the claim.
    narrows: SkipJsonSchema[bool] = False
    # Published objections are `supports` or `not_checked`. None is an older report.
    verdict: SkipJsonSchema[ClaimVerdict | None] = None


class ClaimCaveat(str, Enum):
    """A known way to read more into a statement than its evidence shows."""

    # The statement denies an effect and rests on an equivalence test or names one.
    # This does not say that the test was passed, nor which margin it used.
    EQUIVALENCE_TEST = "equivalence_test"


class Claim(BaseModel):
    """A falsifiable statement connected to supporting and opposing evidence."""

    id: str = Field(default_factory=lambda: f"claim-{uuid4().hex}")
    statement: str
    evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence: list[CounterEvidence] = Field(default_factory=list)
    confidence: Confidence = Confidence.MEDIUM
    uncertainty_notes: list[str] = Field(default_factory=list)
    # Private verbatim passages by evidence ID, removed from public reports.
    quotes: SkipJsonSchema[dict[str, str]] = Field(default_factory=dict)
    # None only in reports made without verification or before graph v14.
    verdict: ClaimVerdict | None = None
    # Set by the report contract alone, together with the matching uncertainty note.
    caveat: SkipJsonSchema[ClaimCaveat | None] = None


class ClaimEvidenceVerification(BaseModel):
    """A verdict bound to one existing claim and one of its cited records."""

    claim_id: str
    evidence_id: str
    verdict: ClaimVerificationVerdict
    quote: str | None = Field(default=None, max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=10)
    confidence: Confidence = Confidence.MEDIUM
    claim_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    verifier_version: str = Field(min_length=1, max_length=120)


class ClaimVerificationSummary(BaseModel):
    """Privacy-safe aggregate emitted by claim verification."""

    status: VerificationStatus
    claim_count: int = Field(default=0, ge=0)
    cited_claim_count: int = Field(default=0, ge=0)
    verified_claim_count: int = Field(default=0, ge=0)
    pair_count: int = Field(default=0, ge=0)
    verified_pair_count: int = Field(default=0, ge=0)
    coverage_ratio: float = Field(default=0.0, ge=0, le=1)
    supported_claim_count: int = Field(default=0, ge=0)
    contradicted_claim_count: int = Field(default=0, ge=0)
    insufficient_claim_count: int = Field(default=0, ge=0)
    unverifiable_claim_count: int = Field(default=0, ge=0)
    # The part of `unverifiable_claim_count` that no verifier answered for.
    not_checked_claim_count: int = Field(default=0, ge=0)
    high_confidence_unsubstantiated_count: int = Field(default=0, ge=0)
    exact_quote_ratio: float = Field(default=0.0, ge=0, le=1)
    failure_code: str | None = Field(default=None, max_length=120)


class OpenQuestion(BaseModel):
    """A material uncertainty that remains after the research run."""

    question: str
    why_it_matters: str
    suggested_next_step: str | None = None


class TrackSummary(BaseModel):
    """Public account of one search track in a finished run."""

    origin: Origin
    status: TrackStatus
    query_count: int = Field(default=0, ge=0)
    hit_count: int = Field(default=0, ge=0)
    opened_count: int = Field(default=0, ge=0)
    # The part of the opened works that a reader could evaluate.
    read_count: int | None = Field(default=None, ge=0)
    # Works cited by any published claim or objection, whatever its verdict.
    # None only in reports made before this count existed.
    cited_count: int | None = Field(default=None, ge=0)
    # The part of them that a confirmed claim or objection relies on.
    used_count: int = Field(default=0, ge=0)


class ResearchReport(BaseModel):
    """Structured result of an Abundance research run."""

    inquiry_id: str
    title: str
    summary: str
    claims: list[Claim] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)
    tracks: list[TrackSummary] = Field(default_factory=list)
    excluded: list[ExcludedWork] = Field(default_factory=list)
    # None in reports made before notices were looked up.
    notices: NoticeCheck | None = None
    confidence: Confidence = Confidence.MEDIUM
    markdown: str = ""
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
