"""Ports used by the Abundance research application."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    EvidenceAssessment,
    EvidenceRecord,
    Finding,
    Inquiry,
    Lead,
    NoticeCheck,
    OpenQuestion,
    Origin,
    PublicationNotice,
    ResearchFacet,
    ResearchMode,
    ResearchPlan,
    ResearchReport,
    ResearchUnit,
    TrackResult,
    WorkReading,
)


@dataclass(frozen=True, slots=True)
class ResearchCommand:
    """Validated input for one independent research run."""

    run_id: str
    inquiry: Inquiry
    model: str
    mode: ResearchMode
    include_claim_checks: bool = False

    def to_payload(self) -> dict[str, Any]:
        """Serialize the command for LangGraph state and checkpointing."""
        return {
            "run_id": self.run_id,
            "inquiry": self.inquiry.model_dump(mode="json"),
            "model": self.model,
            "mode": self.mode.value,
            "include_claim_checks": self.include_claim_checks,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> ResearchCommand:
        """Reconstruct a command at an application-node boundary."""
        inquiry = Inquiry.model_validate(payload["inquiry"])
        return cls(
            run_id=str(payload["run_id"]),
            inquiry=inquiry,
            model=str(payload["model"]),
            mode=ResearchMode(payload["mode"]),
            include_claim_checks=payload.get("include_claim_checks") is True,
        )


@dataclass(frozen=True, slots=True)
class ReportText:
    """Prose written only after the claims were checked."""

    title: str
    summary: str
    open_questions: tuple[OpenQuestion, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkCandidate:
    """Bibliographic facts for choosing a work before its text is paid for."""

    key: str
    title: str
    host: str = ""
    year: int | None = None


@dataclass(frozen=True, slots=True)
class Screening:
    """Relevant works by key, best first. Works in neither list are left out."""

    studies: tuple[str, ...] = ()
    # Pages about research by others. They point to studies and rarely replace them.
    reports: tuple[str, ...] = ()


class PlanningModel(Protocol):
    """Create an inspectable research plan without executing tools."""

    async def create_plan(self, inquiry: Inquiry, *, model: str) -> ResearchPlan:
        """Return a plan tied to the supplied inquiry."""


class RetrievalAgent(Protocol):
    """Read-only search agent for one track."""

    @property
    def name(self) -> str:
        """Return the stable agent name."""

    @property
    def origin(self) -> Origin:
        """Return the track this agent serves."""

    async def search(self, unit: ResearchUnit, *, max_results: int) -> TrackResult:
        """Run one approved query and return citable text, leads or both."""


class NoticeRegister(Protocol):
    """Look up what publishers announced about a work."""

    @property
    def check(self) -> NoticeCheck:
        """Tell whether a list is available, and its date."""

    def find(self, *identifiers: str | None) -> PublicationNotice | None:
        """Return the weightiest notice under any exact DOI, link or work key."""


class LeadOpener(Protocol):
    """Fetch public originals for works that were found locally."""

    async def open(
        self, leads: Sequence[Lead], *, max_fallbacks: int = 0, questions: Sequence[str] = ()
    ) -> Mapping[str, EvidenceRecord]:
        """Return opened records by lead key.

        `max_fallbacks` limits searches by title for links that did not open.
        `questions` select passages from long texts and never leave the process.

        Omit leads that could not be opened or whose title does not match. Raise
        ResearchFailure only if the whole call failed.
        """


class ScreeningModel(Protocol):
    """Choose works by title before any of them is opened or read."""

    async def screen_works(
        self,
        inquiry: Inquiry,
        facets: Sequence[ResearchFacet],
        candidates: Sequence[WorkCandidate],
        *,
        model: str,
    ) -> Screening:
        """Return known keys only. An empty result means that nothing is relevant."""


class ReadingModel(Protocol):
    """Read one work and extract findings that are bound to its text."""

    async def read_work(
        self,
        inquiry: Inquiry,
        record: EvidenceRecord,
        questions: Sequence[str],
        *,
        model: str,
        open_points: Sequence[str] = (),
    ) -> WorkReading:
        """Return one assessment and only findings with a verbatim quote.

        `open_points` is only given for a second reading of the same work. It names
        what the first one left open. Findings refer to it by number in `settles`.
        """


class GapModel(Protocol):
    """Name the evidence that is still missing before synthesis."""

    async def find_gaps(
        self,
        inquiry: Inquiry,
        plan: ResearchPlan,
        evidence: Sequence[EvidenceRecord],
        findings: Sequence[Finding],
        *,
        max_gaps: int,
        model: str,
    ) -> Sequence[ResearchFacet]:
        """Return follow-up facets, or nothing if the findings suffice."""


class CompositionModel(Protocol):
    """Turn findings into atomic claims."""

    async def compose_claims(
        self,
        inquiry: Inquiry,
        plan: ResearchPlan,
        evidence: Sequence[EvidenceRecord],
        findings: Sequence[Finding],
        *,
        max_claims: int,
        model: str,
    ) -> Sequence[Claim]:
        """Return claims whose evidence IDs and quotes come from known findings."""

    async def repair_claims(
        self,
        inquiry: Inquiry,
        claims: Sequence[Claim],
        rows: Sequence[ClaimEvidenceVerification],
        *,
        model: str,
        remarks: Mapping[str, str] | None = None,
    ) -> Sequence[Claim]:
        """Return narrower statements under the same IDs. Omit hopeless claims.

        `remarks` explains by claim ID what the wording has to lose.
        """


class ReportModel(Protocol):
    """Write the summary after verification."""

    async def write_report(
        self,
        inquiry: Inquiry,
        confirmed: Sequence[Claim],
        unconfirmed: Sequence[Claim],
        searched: Sequence[str],
        *,
        model: str,
    ) -> ReportText:
        """Return text in which every summary sentence rests on a confirmed claim.

        An empty summary makes the graph list the confirmed claims with their sources.
        """


class ResearchModel(
    PlanningModel,
    ScreeningModel,
    ReadingModel,
    GapModel,
    CompositionModel,
    ReportModel,
    Protocol,
):
    """All model roles of one research run except verification."""


class EvidenceAssessmentModel(Protocol):
    """Assess admitted evidence without changing the admitted source set."""

    async def assess_evidence(
        self,
        inquiry: Inquiry,
        evidence: Sequence[EvidenceRecord],
        *,
        model: str,
    ) -> Sequence[EvidenceAssessment]:
        """Return bound semantic assessments for known evidence IDs only."""


class ClaimVerificationModel(Protocol):
    """Verify existing claim/citation pairs without introducing new evidence."""

    async def verify_claims(
        self,
        inquiry: Inquiry,
        report: ResearchReport,
        *,
        model: str,
    ) -> Sequence[ClaimEvidenceVerification]:
        """Return verdicts for known claims and their existing evidence links only."""
