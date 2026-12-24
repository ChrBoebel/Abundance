import asyncio
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from abundance_research.adapters.models import OpenRouterResearchModel
from abundance_research.application.claim_verification import claim_content_sha256
from abundance_research.application.contracts import ResearchCommand
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationVerdict,
    Confidence,
    EvidenceAssessment,
    EvidenceRecord,
    Inquiry,
    ResearchMode,
    ResearchPlan,
    ResearchReport,
    ResearchUnit,
    SourceKind,
)


class FakePlanner:
    async def create_plan(self, inquiry: Inquiry, *, model: str) -> ResearchPlan:
        return ResearchPlan(
            inquiry_id=inquiry.id,
            objective="Test the proposition",
            research_questions=["Question one", "Question two", "Question three"],
            falsification_questions=["What contradicts the proposition?"],
        )


class TrackingEvidenceSource:
    name = "tracking-source"

    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0

    async def search(self, unit: ResearchUnit, *, max_results: int) -> list[EvidenceRecord]:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.005)
        self.active -= 1
        return [
            EvidenceRecord(
                id=f"ev-{unit.id}",
                title=f"Source for {unit.question}",
                url=f"https://example.org/{unit.id}?utm_source=test",
                excerpt="Observed evidence",
                relation=unit.relation,
                research_unit_id=unit.id,
            )
        ][:max_results]


class FullPlanner:
    async def create_plan(self, inquiry: Inquiry, *, model: str) -> ResearchPlan:
        return ResearchPlan(
            inquiry_id=inquiry.id,
            objective="Compare findings",
            research_questions=[f"Question {i}" for i in range(10)],
            falsification_questions=["Counter"],
        )


class FullSource:
    name = "full-source"

    async def search(self, unit: ResearchUnit, *, max_results: int) -> list[EvidenceRecord]:
        # Finish out of order and deliberately omit the optional unit ID.
        await asyncio.sleep(0.01 if unit.question == "Question 0" else 0)
        name = unit.question.split()[-1]
        return [
            EvidenceRecord(
                id=f"{name}-{rank}",
                title=unit.question,
                url=f"https://example.org/{name}/{rank}",
                excerpt=f"Finding {rank}",
                relation=unit.relation,
            )
            for rank in range(max_results)
        ]


class InventingSynthesizer:
    async def synthesize(
        self,
        inquiry: Inquiry,
        plan: ResearchPlan,
        evidence: list[EvidenceRecord],
        *,
        model: str,
    ) -> ResearchReport:
        # A misbehaving adapter can also edit the list it was given in place.
        evidence[0].url = "https://attacker.invalid/rewritten"
        return ResearchReport(
            inquiry_id="wrong-inquiry",
            title="Bound report",
            summary="A conditional result.",
            confidence=Confidence.MEDIUM,
            evidence=[
                EvidenceRecord(
                    id="ev-invented",
                    title="Invented",
                    url="https://attacker.invalid/source",
                    excerpt="Not admitted",
                )
            ],
            claims=[
                Claim(
                    statement="Only admitted references survive",
                    evidence_ids=[evidence[0].id, "ev-invented"],
                )
            ],
            markdown="<script>unsafe()</script>",
        )


def command(mode: ResearchMode = ResearchMode.BALANCED) -> ResearchCommand:
    inquiry = Inquiry(question="Does the proposition hold?", mode=mode)
    return ResearchCommand(run_id="run-test", inquiry=inquiry, model="mercury", mode=mode)


def test_research_command_round_trips_through_json_graph_state() -> None:
    original = command(ResearchMode.THOROUGH)

    payload = json.loads(json.dumps(original.to_payload()))
    restored = ResearchCommand.from_payload(payload)

    assert restored == original


@pytest.mark.asyncio
async def test_mismatched_plan_never_dispatches_search_or_exposes_another_inquiry() -> None:
    class StalePlanner(FakePlanner):
        async def create_plan(self, inquiry, *, model):
            inquiry.id = "another-inquiry"
            return await super().create_plan(inquiry, model=model)

    source = TrackingEvidenceSource()
    engine = AbundanceResearchEngine(StalePlanner(), [source], InventingSynthesizer())
    events = [event async for event in engine.stream(command())]

    assert [event.type for event in events] == ["inquiry.scoping", "run.metrics", "run.failed"]
    assert events[-1].data["code"] == "model_output_invalid"
    assert source.max_active == 0
    assert "another-inquiry" not in str(events)


@pytest.mark.asyncio
async def test_full_thorough_run_keeps_counter_search_in_dispatch_order() -> None:
    engine = AbundanceResearchEngine(FullPlanner(), [FullSource()], InventingSynthesizer())
    events = [event async for event in engine.stream(command(ResearchMode.THOROUGH))]
    sources = events[-3].data["report"]["evidence"]
    assert [source["id"] for source in sources] == [
        f"{name}-{rank}" for rank in range(6) for name in [*range(9), "Counter"]
    ]


@pytest.mark.asyncio
async def test_engine_emits_domain_events_and_enforces_evidence_boundary() -> None:
    source = TrackingEvidenceSource()
    engine = AbundanceResearchEngine(FakePlanner(), [source], InventingSynthesizer())

    events = [event async for event in engine.stream(command())]

    event_types = [event.type for event in events]
    assert event_types[0] == "inquiry.scoping"
    assert event_types[-3:] == ["report.completed", "run.metrics", "run.completed"]
    assert event_types.count("evidence.discovered") == 4
    assert source.max_active <= 3

    completed = events[-3]
    report = completed.data["report"]
    assert report["inquiry_id"] != "wrong-inquiry"
    assert [item["id"] for item in report["evidence"]] != ["ev-invented"]
    assert all("excerpt" not in item for item in report["evidence"])
    assert report["claims"][0]["evidence_ids"] == [report["evidence"][0]["id"]]
    assert "attacker.invalid" not in str(report)
    assert "<script>" not in completed.data["content"]
    assert completed.data["evaluation"]["broken_evidence_links"] == 0
    assert events[-2].data["metrics"]["duration_ms"] >= 0
    assert events[-2].data["metrics"]["evidence_count"] == 4
    manifest = events[-2].data["metrics"]["manifest"]
    assert manifest["schema_version"] == "1.1"
    assert manifest["graph_version"] == "research-graph-v13"
    assert manifest["outcome"] == "completed"
    assert manifest["requested_model"] == "mercury"
    assert events[-2].data["metrics"]["operation_count"] == 6
    assert events[-2].data["metrics"]["failed_operation_count"] == 0
    assert {
        operation["operation"]
        for operation in events[-2].data["metrics"]["operations"]
    } == {"plan.create", "evidence.search", "report.synthesize"}

    graph_nodes = set(engine.workflow.compiled.get_graph().nodes)
    assert graph_nodes == {
        "__start__",
        "scope_inquiry",
        "create_plan",
        "collect_evidence",
        "review_evidence",
        "assess_evidence",
        "synthesize_report",
        "verify_claims",
        "publish_report",
        "__end__",
    }
    assert "langgraph" not in "".join(event.model_dump_json() for event in events).casefold()


class ShadowAssessor:
    name = "shadow-assessor"

    async def assess_evidence(
        self,
        inquiry: Inquiry,
        evidence: list[EvidenceRecord],
        *,
        model: str,
    ) -> list[EvidenceAssessment]:
        return [
            EvidenceAssessment(
                evidence_id=record.id,
                relation=AssessedEvidenceRelation.IRRELEVANT,
                relevance=Confidence.LOW,
                source_kind=SourceKind.OTHER,
                is_primary=False,
                quote=record.excerpt,
                confidence=Confidence.MEDIUM,
                content_sha256=evidence_content_sha256(record),
                assessor_version="test-assessor-v1",
            )
            for record in evidence
        ]


@pytest.mark.asyncio
async def test_shadow_assessment_is_measured_without_rewriting_evidence() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        assessor=ShadowAssessor(),
    )

    events = [event async for event in engine.stream(command())]

    completed = next(event for event in events if event.type == "report.completed")
    summary = completed.data["evaluation"]["evidence_assessment"]
    assert summary["status"] == "complete"
    assert summary["assessed_count"] == 4
    assert summary["irrelevant_count"] == 4
    assert summary["relation_disagreement_count"] == 4
    assert all(
        record["relation"] != "irrelevant"
        for record in completed.data["report"]["evidence"]
    )
    assert [event.type for event in events].count("evidence.assessment.completed") == 1
    metrics = next(event.data["metrics"] for event in events if event.type == "run.metrics")
    assert metrics["operation_count"] == 7
    assert any(
        operation["operation"] == "evidence.assess"
        for operation in metrics["operations"]
    )


class FailingShadowAssessor:
    name = "failing-shadow-assessor"

    async def assess_evidence(
        self,
        inquiry: Inquiry,
        evidence: list[EvidenceRecord],
        *,
        model: str,
    ) -> list[EvidenceAssessment]:
        raise ResearchFailure(
            FailureCode.PROVIDER_UNAVAILABLE,
            "Die Shadow-Prüfung ist nicht verfügbar.",
            retryable=True,
            cause=RuntimeError("private assessment provider details"),
        )


@pytest.mark.asyncio
async def test_shadow_assessment_failure_never_blocks_or_leaks_into_report() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        assessor=FailingShadowAssessor(),
    )

    events = [event async for event in engine.stream(command())]

    assert events[-1].type == "run.completed"
    completed = next(event for event in events if event.type == "report.completed")
    summary = completed.data["evaluation"]["evidence_assessment"]
    assert summary["status"] == "unavailable"
    assert summary["failure_code"] == "provider_unavailable"
    metrics = next(event.data["metrics"] for event in events if event.type == "run.metrics")
    assert metrics["failed_operation_count"] == 1
    assert metrics["manifest"]["outcome"] == "completed"
    assert "private assessment provider details" not in "".join(
        event.model_dump_json() for event in events
    )


class ShadowVerifier:
    name = "shadow-verifier"

    def __init__(self, verdict: ClaimVerificationVerdict) -> None:
        self.models: list[str] = []
        self.verdict = verdict

    async def verify_claims(
        self,
        inquiry: Inquiry,
        report: ResearchReport,
        *,
        model: str,
    ) -> list[ClaimEvidenceVerification]:
        self.models.append(model)
        evidence = {record.id: record for record in report.evidence}
        return [
            ClaimEvidenceVerification(
                claim_id=claim.id,
                evidence_id=evidence_id,
                verdict=self.verdict,
                quote=evidence[evidence_id].excerpt,
                confidence=Confidence.HIGH,
                claim_sha256=claim_content_sha256(claim),
                evidence_sha256=evidence_content_sha256(evidence[evidence_id]),
                verifier_version="test-verifier-v1",
            )
            for claim in report.claims
            for evidence_id in claim.evidence_ids
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict,metric",
    [
        (ClaimVerificationVerdict.SUPPORTS, "supported_claim_count"),
        (ClaimVerificationVerdict.CONTRADICTS, "contradicted_claim_count"),
    ],
)
async def test_shadow_claim_verification_is_measured_without_rewriting_report(
    verdict: ClaimVerificationVerdict, metric: str
) -> None:
    verifier = ShadowVerifier(verdict)
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        verifier=verifier,
        verification_model_alias="deepseek-v4-flash",
    )

    events = [event async for event in engine.stream(command())]

    completed = next(event for event in events if event.type == "report.completed")
    summary = completed.data["evaluation"]["claim_verification"]
    assert summary["status"] == "complete"
    assert summary["claim_count"] == 1
    assert summary["verified_claim_count"] == 1
    assert summary[metric] == 1
    assert completed.data["report"]["confidence"] == "medium"
    assert completed.data["report"]["claims"][0]["confidence"] == "medium"
    assert summary["high_confidence_unsubstantiated_count"] == 0
    assert verifier.models == ["deepseek-v4-flash"]
    assert completed.data["report"]["claims"][0]["statement"] == (
        "Only admitted references survive"
    )
    assert [event.type for event in events].count("claim.verification.completed") == 1
    metrics = next(event.data["metrics"] for event in events if event.type == "run.metrics")
    assert metrics["operation_count"] == 7
    assert any(
        operation["operation"] == "claim.verify"
        for operation in metrics["operations"]
    )


class FailingShadowVerifier:
    name = "failing-shadow-verifier"

    async def verify_claims(
        self,
        inquiry: Inquiry,
        report: ResearchReport,
        *,
        model: str,
    ) -> list[ClaimEvidenceVerification]:
        raise ResearchFailure(
            FailureCode.PROVIDER_UNAVAILABLE,
            "Die Shadow-Claim-Verifikation ist nicht verfügbar.",
            retryable=True,
            cause=RuntimeError("private verification provider details"),
        )


@pytest.mark.asyncio
async def test_workspace_projects_only_bound_direct_pairs_and_no_verifier_prose() -> None:
    class MultipleClaims(InventingSynthesizer):
        async def synthesize(self, inquiry, plan, evidence, *, model):
            report = await super().synthesize(inquiry, plan, evidence, model=model)
            report.claims = [
                Claim(id=f"c-{i}", statement=f"Observation {i}", evidence_ids=[evidence[0].id])
                for i in range(5)
            ]
            return report

    class PartialVerifier(ShadowVerifier):
        async def verify_claims(self, inquiry, report, *, model):
            rows = await super().verify_claims(inquiry, report, model=model)
            rows[0].limitations = ["Private verifier text"]
            rows[1].verdict = ClaimVerificationVerdict.CONTRADICTS
            rows[2].verdict = ClaimVerificationVerdict.INSUFFICIENT
            rows[2].quote = None
            rows[3].verdict = ClaimVerificationVerdict.UNVERIFIABLE
            rows[4].claim_sha256 = "0" * 64
            uncited = rows[4].model_copy(
                update={
                    "claim_sha256": claim_content_sha256(report.claims[4]),
                    "evidence_id": report.evidence[1].id,
                }
            )
            return [*rows, rows[0], uncited]

    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        MultipleClaims(),
        verifier=PartialVerifier(ClaimVerificationVerdict.SUPPORTS),
    )
    request = ResearchCommand.from_payload({**command().to_payload(), "include_claim_checks": True})
    events = [event async for event in engine.stream(request)]
    data = next(event.data for event in events if event.type == "report.completed")
    evidence_id = data["report"]["evidence"][0]["id"]
    assert data["claim_checks"] == [
        {
            "claim_id": f"c-{i}",
            "evidence_id": evidence_id,
            "verdict": verdict,
            "has_exact_quote": i != 2,
        }
        for i, verdict in enumerate(("supports", "contradicts", "insufficient", "unverifiable"))
    ]
    summary = data["evaluation"]["claim_verification"]
    assert summary["status"] == "partial"
    assert summary["verified_pair_count"] == 4
    assert summary["pair_count"] == 5
    assert "claim_checks" not in str(data["report"]) + str(data["evaluation"])
    assert "Private verifier text" not in str(events)
    assert all("claim_checks" not in e.data for e in events if e.type != "report.completed")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "verifier"),
    [(False, ShadowVerifier(ClaimVerificationVerdict.SUPPORTS)), (True, None), (True, FailingShadowVerifier())],
)
async def test_no_workspace_checks_without_opt_in_or_usable_verification(enabled, verifier) -> None:
    request = ResearchCommand.from_payload({**command().to_payload(), "include_claim_checks": enabled})
    engine = AbundanceResearchEngine(
        FakePlanner(), [TrackingEvidenceSource()], InventingSynthesizer(), verifier=verifier
    )
    events = [event async for event in engine.stream(request)]
    assert events[-1].type == "run.completed"
    assert all("claim_checks" not in event.data for event in events)


@pytest.mark.asyncio
async def test_partial_claim_verification_keeps_only_bound_rows_and_safe_failure_code() -> None:
    class FiveClaims:
        async def synthesize(self, inquiry, plan, evidence, *, model):
            return ResearchReport(
                inquiry_id=inquiry.id,
                title="Results",
                summary="Five observations.",
                claims=[
                    Claim(id=f"c-{i}", statement=f"Observation {i}", evidence_ids=[evidence[0].id])
                    for i in range(5)
                ],
            )

    calls = []

    class FakeChatModel:
        def with_structured_output(self, schema, **kwargs):
            return self

        async def ainvoke(self, messages):
            pairs = json.loads(messages[1].content)["pairs"]
            calls.append([pair["claim"] for pair in pairs])
            if pairs[0]["claim"] == "Observation 2":
                raise TimeoutError("private provider details")
            return {
                "verdicts": [
                    {
                        "pair": pair["pair"],
                        "first_sentence": min(map(int, pair["evidence_sentences"])),
                        "last_sentence": max(map(int, pair["evidence_sentences"])),
                        "verdict": "supports",
                    }
                    for pair in pairs
                ]
            }

    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        FiveClaims(),
        verifier=OpenRouterResearchModel(
            "test-key", chat_model_factory=lambda model_id, max_tokens: FakeChatModel()
        ),
        verification_model_alias="deepseek-v4-flash",
        checkpointer=InMemorySaver(),
    )
    events = [event async for event in engine.stream(command())]
    snapshot = await engine.workflow.compiled.aget_state(
        {"configurable": {"thread_id": "run-test"}}
    )
    assert sorted(calls) == [
        ["Observation 0", "Observation 1"],
        ["Observation 2", "Observation 3"],
    ]
    assert events[-1].type == "run.completed"
    metrics = next(event.data["metrics"] for event in events if event.type == "run.metrics")
    operation = next(op for op in metrics["operations"] if op["operation"] == "claim.verify")
    assert operation["outcome"] == "succeeded"
    assert operation["result_count"] == 2
    completed = next(event for event in events if event.type == "report.completed")
    summary = completed.data["evaluation"]["claim_verification"]
    verification = next(event for event in events if event.type == "claim.verification.completed")
    assert summary == verification.data["summary"]
    assert summary == snapshot.values["claim_verification_summary"]
    assert summary["status"] == "partial"
    assert summary["failure_code"] == "provider_unavailable"
    assert summary["pair_count"] == 5
    assert summary["verified_pair_count"] == summary["supported_claim_count"] == 2
    assert summary["unverifiable_claim_count"] == 3
    assert [row["claim_id"] for row in snapshot.values["claim_verifications"]] == ["c-0", "c-1"]
    assert "private provider details" not in str(events) + str(snapshot.values)


@pytest.mark.asyncio
async def test_shadow_bindings_use_original_inputs_and_checkpoint_only_valid_rows() -> None:
    class MutatingAssessor(ShadowAssessor):
        async def assess_evidence(self, inquiry, evidence, *, model):
            evidence[0].excerpt = "Changed by assessor"
            rows = await super().assess_evidence(inquiry, evidence, model=model)
            rows[1].quote = "Fabricated"
            return [*rows, rows[-1]]

    class MutatingVerifier(ShadowVerifier):
        async def verify_claims(self, inquiry, report, *, model):
            report.claims[0].statement = "Changed by verifier"
            return await super().verify_claims(inquiry, report, model=model)

    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        assessor=MutatingAssessor(),
        verifier=MutatingVerifier(ClaimVerificationVerdict.SUPPORTS),
        checkpointer=InMemorySaver(),
    )
    events = [event async for event in engine.stream(command())]
    snapshot = await engine.workflow.compiled.aget_state(
        {"configurable": {"thread_id": "run-test"}}
    )

    assert events[-1].type == "run.completed"
    evaluation = events[-3].data["evaluation"]
    assert evaluation["evidence_assessment"]["status"] == "partial"
    assert evaluation["evidence_assessment"]["assessed_count"] == 2
    assert evaluation["claim_verification"]["status"] == "partial"
    assert evaluation["claim_verification"]["supported_claim_count"] == 0
    assert len(snapshot.values["evidence_assessments"]) == 2
    assert snapshot.values["claim_verifications"] == []
    assert "Changed by" not in str(snapshot.values)
    assert "Fabricated" not in str(snapshot.values)


@pytest.mark.asyncio
async def test_malformed_shadow_results_never_block_publication() -> None:
    class BrokenAdapter(ShadowAssessor):
        async def assess_evidence(self, inquiry, evidence, *, model):
            rows = await super().assess_evidence(inquiry, evidence, model=model)
            rows[0].limitations = ["private assessment details"] * 11
            return rows

        async def verify_claims(self, inquiry, report, *, model):
            return [None]

    adapter = BrokenAdapter()
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        assessor=adapter,
        verifier=adapter,
    )
    events = [event async for event in engine.stream(command())]

    assert events[-1].type == "run.completed"
    assert events[-2].data["metrics"]["failed_operation_count"] == 2
    for key in ("evidence_assessment", "claim_verification"):
        summary = events[-3].data["evaluation"][key]
        assert summary["status"] == "unavailable"
        assert summary["failure_code"] == "model_output_invalid"
    assert "private assessment details" not in str(events)


@pytest.mark.asyncio
async def test_shadow_claim_verification_failure_never_blocks_or_leaks() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        verifier=FailingShadowVerifier(),
    )

    events = [event async for event in engine.stream(command())]

    assert events[-1].type == "run.completed"
    completed = next(event for event in events if event.type == "report.completed")
    summary = completed.data["evaluation"]["claim_verification"]
    assert summary["status"] == "unavailable"
    assert summary["failure_code"] == "provider_unavailable"
    metrics = next(event.data["metrics"] for event in events if event.type == "run.metrics")
    assert metrics["failed_operation_count"] == 1
    assert metrics["manifest"]["outcome"] == "completed"
    assert "private verification provider details" not in "".join(
        event.model_dump_json() for event in events
    )


class FailingEvidenceSource:
    name = "failing-source"

    async def search(self, unit: ResearchUnit, *, max_results: int) -> list[EvidenceRecord]:
        raise ResearchFailure(
            FailureCode.PROVIDER_UNAVAILABLE,
            "Die Testquelle ist nicht verfügbar.",
            retryable=True,
            cause=RuntimeError("private provider details"),
        )


@pytest.mark.asyncio
async def test_partial_search_failure_allows_publication_with_remaining_sources() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(), [FailingEvidenceSource(), TrackingEvidenceSource()], InventingSynthesizer()
    )
    events = [event async for event in engine.stream(command(ResearchMode.QUICK))]

    assert events[-1].type == "run.completed"
    assert events[-2].data["metrics"]["failed_operation_count"] == 3
    assert len(events[-3].data["report"]["evidence"]) == 3
    assert sum(event.type == "evidence.search.failed" for event in events) == 3
    assert "private provider details" not in str(events)


@pytest.mark.asyncio
async def test_engine_never_streams_private_provider_errors() -> None:
    engine = AbundanceResearchEngine(FakePlanner(), [FailingEvidenceSource()], InventingSynthesizer())

    events = [event async for event in engine.stream(command(ResearchMode.QUICK))]

    assert events[-1].type == "run.failed"
    assert events[-2].type == "run.metrics"
    assert events[-2].data["metrics"]["duration_ms"] >= 0
    assert events[-2].data["metrics"]["manifest"]["outcome"] == "failed"
    assert (
        events[-2].data["metrics"]["manifest"]["failure_code"]
        == "provider_unavailable"
    )
    assert events[-2].data["metrics"]["failed_operation_count"] == 3
    assert all(
        operation.get("failure_code") == "provider_unavailable"
        for operation in events[-2].data["metrics"]["operations"]
        if operation["outcome"] == "failed"
    )
    payload = events[-1].model_dump_json()
    assert "private provider details" not in payload
    assert events[-1].data["code"] == "provider_unavailable"
    assert events[-1].data["correlation_id"] == "run-test"


class MixedSafetyEvidenceSource:
    name = "mixed-source"

    async def search(self, unit: ResearchUnit, *, max_results: int) -> list[EvidenceRecord]:
        return [
            EvidenceRecord(
                id=f"ev-safe-{unit.id}",
                title="Safe source",
                url=f"https://example.org/{unit.id}?utm_campaign=private",
                excerpt="Safe evidence",
                research_unit_id=unit.id,
            ),
            EvidenceRecord(
                id=f"ev-unsafe-{unit.id}",
                title="Unsafe source",
                url="javascript:alert(document.domain)",
                excerpt="Untrusted evidence",
                research_unit_id=unit.id,
            ),
        ][:max_results]


@pytest.mark.asyncio
async def test_engine_streams_only_policy_admitted_evidence() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [MixedSafetyEvidenceSource()],
        InventingSynthesizer(),
    )

    events = [event async for event in engine.stream(command(ResearchMode.QUICK))]
    discovered = [event for event in events if event.type == "evidence.discovered"]

    assert discovered
    assert all(event.data["evidence"]["url"].startswith("https://") for event in discovered)
    assert all("utm_campaign" not in event.data["evidence"]["url"] for event in discovered)
    assert "javascript:" not in "".join(event.model_dump_json() for event in events)


@pytest.mark.asyncio
async def test_graph_checkpoint_contains_serializable_abundance_state() -> None:
    checkpointer = InMemorySaver()
    engine = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        checkpointer=checkpointer,
    )

    events = [event async for event in engine.stream(command(ResearchMode.QUICK))]
    snapshot = await engine.workflow.compiled.aget_state(
        {"configurable": {"thread_id": "run-test"}}
    )

    assert events[-1].type == "run.completed"
    assert snapshot.values["report"]["title"] == "Bound report"
    json.dumps(snapshot.values)


@pytest.mark.asyncio
async def test_new_command_does_not_resume_or_accumulate_old_evidence() -> None:
    engine = AbundanceResearchEngine(
        FakePlanner(), [TrackingEvidenceSource()], InventingSynthesizer(),
        checkpointer=InMemorySaver(),
    )
    first = [event async for event in engine.stream(command())]
    second_command = command(ResearchMode.QUICK)
    second = [event async for event in engine.stream(second_command)]

    original = first[-3].data["report"]["evidence"]
    report = second[-3].data["report"]
    assert report["inquiry_id"] == second_command.inquiry.id
    assert len(report["evidence"]) == 3
    assert not {item["id"] for item in original}.intersection(
        item["id"] for item in report["evidence"]
    )


@pytest.mark.asyncio
async def test_failed_search_never_leaves_a_previous_report_in_current_state() -> None:
    saver = InMemorySaver()
    first = AbundanceResearchEngine(
        FakePlanner(),
        [TrackingEvidenceSource()],
        InventingSynthesizer(),
        assessor=ShadowAssessor(),
        verifier=ShadowVerifier(ClaimVerificationVerdict.SUPPORTS),
        checkpointer=saver,
    )
    second = AbundanceResearchEngine(
        FakePlanner(), [FailingEvidenceSource()], InventingSynthesizer(), checkpointer=saver
    )
    assert [event.type async for event in first.stream(command())][-1] == "run.completed"
    assert [event.type async for event in second.stream(command())][-1] == "run.failed"
    snapshot = await second.workflow.compiled.aget_state(
        {"configurable": {"thread_id": "run-test"}}
    )
    for key in ("evidence", "evidence_assessments", "claim_verifications", "report", "evaluation"):
        assert not snapshot.values.get(key)


@pytest.mark.asyncio
async def test_final_checkpoint_failure_does_not_publish_success(caplog) -> None:
    class FailingSaver(InMemorySaver):
        async def aput(self, config, checkpoint, metadata, new_versions):
            if checkpoint["channel_values"].get("evaluation"):
                raise RuntimeError("private persistence details")
            return await super().aput(config, checkpoint, metadata, new_versions)

    engine = AbundanceResearchEngine(
        FakePlanner(), [TrackingEvidenceSource()], InventingSynthesizer(),
        checkpointer=FailingSaver(),
    )
    events = [event async for event in engine.stream(command())]

    assert [event.type for event in events if event.type.startswith(("report.", "run."))] == [
        "run.metrics",
        "run.failed",
    ]
    metrics = events[-2].data["metrics"]
    assert metrics["manifest"]["outcome"] == "failed"
    assert metrics["event_count"] == len(events) - 2
    assert metrics["claim_count"] == 0
    assert events[-1].data["code"] == "internal_error"
    assert "private persistence details" not in caplog.text
    assert "private persistence details" not in str(events)


@pytest.mark.asyncio
async def test_usage_reporting_failure_preserves_run_outcome_and_releases_gate(caplog) -> None:
    class BrokenReporter(FakePlanner):
        def drain_usage(self, inquiry_id):
            raise RuntimeError("private accounting details")

    engine = AbundanceResearchEngine(
        BrokenReporter(), [TrackingEvidenceSource()], InventingSynthesizer()
    )
    for _ in range(2):
        events = [event async for event in engine.stream(command())]
        assert events[-1].type == "run.completed"
        assert events[-2].data["metrics"]["usage"]["cost_usd"] is None
        assert "private accounting details" not in str(events)
    assert "private accounting details" not in caplog.text


class BlockingEvidenceSource:
    name = "blocking-source"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()

    async def search(self, unit: ResearchUnit, *, max_results: int) -> list[EvidenceRecord]:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return []


@pytest.mark.asyncio
async def test_stream_cancellation_reaches_running_graph_node() -> None:
    source = BlockingEvidenceSource()
    engine = AbundanceResearchEngine(FakePlanner(), [source], InventingSynthesizer())

    async def consume() -> None:
        async for _ in engine.stream(command(ResearchMode.QUICK)):
            pass

    task = asyncio.create_task(consume())
    await asyncio.wait_for(source.started.wait(), timeout=1)
    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(source.cancelled.wait(), timeout=1)


@pytest.mark.asyncio
async def test_closing_paused_stream_awaits_search_cleanup_and_releases_gate() -> None:
    source = BlockingEvidenceSource()
    engine = AbundanceResearchEngine(FakePlanner(), [source], InventingSynthesizer())
    stream = engine.stream(command(ResearchMode.QUICK))
    async for event in stream:
        if event.type == "evidence.search.started":
            await asyncio.wait_for(source.started.wait(), timeout=1)
            break
    await stream.aclose()

    assert source.cancelled.is_set()
    restarted = engine.stream(command(ResearchMode.QUICK))
    assert (await anext(restarted)).type == "inquiry.scoping"
    await restarted.aclose()
