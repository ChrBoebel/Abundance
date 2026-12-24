"""Offline model roles and search agents shared by graph tests."""

import asyncio

from abundance_research.application.claim_verification import claim_content_sha256
from abundance_research.application.contracts import (
    ReportText,
    ResearchCommand,
    Screening,
)
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationVerdict,
    Confidence,
    CounterEvidence,
    EvidenceAssessment,
    EvidenceRecord,
    EvidenceRelation,
    Finding,
    Inquiry,
    Lead,
    Origin,
    ResearchFacet,
    ResearchMode,
    ResearchPlan,
    SourceKind,
    TrackResult,
    WorkReading,
)


def facet(question: str, relation: EvidenceRelation = EvidenceRelation.CONTEXT) -> ResearchFacet:
    return ResearchFacet(
        question=question,
        relation=relation,
        queries={origin: f"{origin.value}: {question}" for origin in Origin},
    )


class FakeModel:
    """Take one finding from every work and one claim from every finding."""

    name = "fake-model"

    def __init__(self, *, gaps=(), facets=("Question one", "Question two")) -> None:
        self.calls: list[str] = []
        self.models: dict[str, str] = {}
        self.gaps = list(gaps)
        self.facets = [facet(question) for question in facets]
        self.facets.append(facet("What contradicts it?", EvidenceRelation.CHALLENGES))
        self.written: dict[str, list] = {}

    def _call(self, role: str, model: str) -> None:
        self.calls.append(role)
        self.models[role] = model

    async def create_plan(self, inquiry: Inquiry, *, model: str) -> ResearchPlan:
        self._call("plan", model)
        return ResearchPlan(
            inquiry_id=inquiry.id, objective="Test the proposition", facets=self.facets
        )

    async def screen_works(self, inquiry, facets, candidates, *, model) -> Screening:
        self._call("screen", model)
        return Screening(studies=tuple(item.key for item in candidates))

    async def read_work(
        self, inquiry, record, questions, *, model, open_points=()
    ) -> WorkReading:
        self._call("reread" if open_points else "read", model)
        return WorkReading(
            assessment=EvidenceAssessment(
                evidence_id=record.id,
                relation=AssessedEvidenceRelation.CONTEXT,
                relevance=Confidence.HIGH,
                source_kind=SourceKind.ACADEMIC,
                is_primary=False,
                quote=record.excerpt,
                content_sha256=evidence_content_sha256(record),
                assessor_version="fake-reader",
            ),
            findings=[
                Finding(
                    evidence_id=record.id,
                    statement=f"{record.title} reports a result",
                    quote=record.excerpt,
                )
            ],
        )

    async def find_gaps(self, inquiry, plan, evidence, findings, *, max_gaps, model):
        self._call("gaps", model)
        return self.gaps

    async def compose_claims(self, inquiry, plan, evidence, findings, *, max_claims, model):
        self._call("compose", model)
        return [
            Claim(
                id=f"claim-{index}",
                statement=finding.statement,
                evidence_ids=[finding.evidence_id],
                quotes={finding.evidence_id: finding.quote},
            )
            for index, finding in enumerate(findings)
        ]

    async def repair_claims(self, inquiry, claims, rows, *, model, remarks=None):
        self._call("repair", model)
        return [
            claim.model_copy(update={"statement": f"Narrower: {claim.statement}"})
            for claim in claims
        ]

    async def write_report(self, inquiry, confirmed, unconfirmed, searched, *, model) -> ReportText:
        self._call("write", model)
        self.written = {"confirmed": confirmed, "unconfirmed": unconfirmed, "searched": searched}
        return ReportText(title="Bound report", summary="A conditional result.")


class FakeAgent:
    """Return one public page per query and measure parallel searches."""

    def __init__(self, origin: Origin = Origin.WEB) -> None:
        self.origin = origin
        self.name = f"fake-{origin.value}"
        self.active = 0
        self.max_active = 0
        self.units = []

    def results(self, unit) -> TrackResult:
        return TrackResult(
            evidence=[
                EvidenceRecord(
                    id=f"ev-{unit.id}",
                    title=f"Source for {unit.question}",
                    url=f"https://example.org/{unit.id}?utm_source=test",
                    excerpt=f"Observed evidence for {unit.question}.",
                )
            ]
        )

    async def search(self, unit, *, max_results: int) -> TrackResult:
        self.units.append(unit)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.005)
            return self.results(unit)
        finally:
            self.active -= 1


class LeadAgent(FakeAgent):
    """Know works locally without being allowed to release any text."""

    def results(self, unit) -> TrackResult:
        return TrackResult(
            leads=[
                Lead(
                    key=f"doi:10.1000/{self.origin.value}-{unit.id}",
                    title=f"Local work for {unit.question}",
                    doi=f"10.1000/{self.origin.value}-{unit.id}",
                    urls=[f"https://doi.org/10.1000/{self.origin.value}-{unit.id}"],
                    origins=[self.origin],
                    unit_id=unit.id,
                    question=unit.intent or unit.question,
                )
            ]
        )


class FakeOpener:
    """Open every lead as a public page."""

    name = "fake-opener"

    def __init__(self) -> None:
        self.opened: list[Lead] = []
        self.fallbacks: list[int] = []

    async def open(self, leads, *, max_fallbacks: int = 0, questions=()):
        self.opened += leads
        self.questions = list(questions)
        self.fallbacks.append(max_fallbacks)
        return {
            lead.key: EvidenceRecord(
                id=f"opened-{lead.key}",
                title=lead.title,
                url=lead.urls[0] if lead.urls else f"https://example.org/{lead.key}",
                excerpt=f"Public text of {lead.title}.",
            )
            for lead in leads
        }


class FakeVerifier:
    """Answer every pair, by default with support."""

    name = "fake-verifier"

    def __init__(self, decide=lambda claim: ClaimVerificationVerdict.SUPPORTS) -> None:
        self.decide = decide
        self.models: list[str] = []
        self.pairs: list[tuple[str, str]] = []

    async def verify_claims(self, inquiry, report, *, model):
        self.models.append(model)
        evidence = {record.id: record for record in report.evidence}
        rows = []
        for claim in report.claims:
            for evidence_id in claim.evidence_ids:
                self.pairs.append((claim.id, evidence_id))
                verdict = self.decide(claim)
                if verdict is None:
                    continue
                rows.append(
                    ClaimEvidenceVerification(
                        claim_id=claim.id,
                        evidence_id=evidence_id,
                        verdict=verdict,
                        quote=evidence[evidence_id].excerpt,
                        claim_sha256=claim_content_sha256(claim),
                        evidence_sha256=evidence_content_sha256(evidence[evidence_id]),
                        verifier_version="fake-verifier",
                    )
                )
        return rows


def objection(record_id: str, quote: str, summary: str = "An objection") -> CounterEvidence:
    return CounterEvidence(summary=summary, evidence_ids=[record_id], quotes={record_id: quote})


def command(mode: ResearchMode = ResearchMode.QUICK, **options) -> ResearchCommand:
    inquiry = Inquiry(question="Does the proposition hold?", mode=mode, language="en")
    return ResearchCommand(run_id="run-test", inquiry=inquiry, model="mercury", mode=mode, **options)


async def collect(engine, request=None) -> list:
    return [event async for event in engine.stream(request or command())]


def only(events, kind: str):
    [event] = [event for event in events if event.type == kind]
    return event


def published(events) -> dict:
    assert [event.type for event in events[-3:]] == [
        "report.completed",
        "run.metrics",
        "run.completed",
    ], events[-1]
    return events[-3].data
