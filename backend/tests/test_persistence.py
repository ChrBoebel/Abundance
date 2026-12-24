import pytest

from abundance_research.application.contracts import ResearchCommand
from abundance_research.domain import Inquiry, ResearchMode
from abundance_research.persistence import (
    InMemoryResearchRunRepository,
    RunFeedback,
    StoredResearchRun,
    validated_claim_checks,
)


def command(run_id: str = "run-persisted") -> ResearchCommand:
    inquiry = Inquiry(question="What evidence should be retained?")
    return ResearchCommand(
        run_id=run_id,
        inquiry=inquiry,
        model="mercury",
        mode=ResearchMode.BALANCED,
    )


async def test_memory_repository_preserves_run_feedback_and_capability_share() -> None:
    repository = InMemoryResearchRunRepository()
    research_command = command()

    await repository.create(research_command)
    await repository.complete(
        research_command.run_id,
        {"title": "Durable result", "claims": [{"id": "claim-1"}]},
        {"claim_evidence_coverage": 1.0},
    )
    await repository.record_metrics(research_command.run_id, {"duration_ms": 25})
    feedback_id = await repository.add_feedback(
        RunFeedback(run_id=research_command.run_id, claim_id="claim-1", rating=1)
    )
    token = await repository.create_share(research_command.run_id)

    stored = await repository.get(research_command.run_id)
    shared = await repository.get_shared(token)
    assert stored is not None
    assert stored.status == "completed"
    assert stored.metrics == {"duration_ms": 25}
    assert feedback_id.startswith("feedback-")
    assert await repository.add_feedback(
        RunFeedback(run_id=research_command.run_id, claim_id="claim-1", rating=-1)
    ) == feedback_id
    assert shared == stored
    assert await repository.get_shared(f"{token}x") is None


async def test_memory_repository_marks_unsettled_run_cancelled() -> None:
    repository = InMemoryResearchRunRepository()
    research_command = command("run-cancelled")

    await repository.create(research_command)
    await repository.cancel(research_command.run_id)

    stored = await repository.get(research_command.run_id)
    assert stored is not None
    assert stored.status == "cancelled"


_REPORT = {
    "claims": [{"id": "c", "evidence_ids": ["a"], "counter_evidence": [{"evidence_ids": ["b"]}]}],
    "evidence": [{"id": "a"}, {"id": "b"}],
}
_SUMMARY = {
    "status": "complete",
    "claim_count": 1,
    "pair_count": 1,
    "verified_pair_count": 1,
    "verified_claim_count": 1,
    "unverifiable_claim_count": 1,
}
_CHECK = {"claim_id": "c", "evidence_id": "a", "verdict": "unverifiable", "has_exact_quote": False}


async def test_workspace_distinguishes_unverified_from_an_unverifiable_verdict() -> None:
    repository = InMemoryResearchRunRepository()
    request = command()
    await repository.create(request)
    partial = {**_SUMMARY, "status": "partial", "verified_pair_count": 0, "verified_claim_count": 0}
    for summary, checks in ((_SUMMARY, None), (partial, []), (_SUMMARY, [_CHECK])):
        await repository.complete(
            request.run_id, _REPORT, {"claim_verification": summary}, claim_checks=checks
        )
        stored = await repository.get(request.run_id)
        assert stored is not None
        assert stored.claim_checks == checks
        private = stored.workspace_payload(include_claim_checks=True)
        assert ("claim_checks" in private) == (checks is not None)
        assert "claim_checks" not in stored.model_dump(mode="json")
        shared = await repository.get_shared(await repository.create_share(request.run_id))
        assert shared is not None and shared.claim_checks is None


@pytest.mark.parametrize(
    "rows",
    [
        "invalid",
        [None],
        [_CHECK, _CHECK],
        [{**_CHECK, "claim_id": "unknown"}],
        [{**_CHECK, "evidence_id": "b"}],
        [{**_CHECK, "verdict": "supports"}],
        [{**_CHECK, "verdict": "contradicts"}],
        [{**_CHECK, "verdict": "unexpected"}],
        [{**_CHECK, "has_exact_quote": "false"}],
        [],
    ],
)
def test_stale_or_malformed_claim_checks_do_not_break_history(rows) -> None:
    stored = StoredResearchRun(
        id="run-1",
        inquiry={},
        model="test",
        mode="balanced",
        status="completed",
        report=_REPORT,
        evaluation={"claim_verification": _SUMMARY},
        claim_checks=rows,
    )
    private = stored.workspace_payload(include_claim_checks=True)
    assert private["report"] == _REPORT
    assert "claim_checks" not in private


@pytest.mark.parametrize(
    "report",
    [
        {**_REPORT, "claims": _REPORT["claims"] * 2},
        {**_REPORT, "evidence": _REPORT["evidence"] * 2},
        {**_REPORT, "claims": [{"id": "c", "evidence_ids": "a"}]},
    ],
)
async def test_workspace_omits_ambiguous_pair_ids(report) -> None:
    repository = InMemoryResearchRunRepository()
    request = command()
    await repository.create(request)
    await repository.complete(
        request.run_id,
        report,
        {"claim_verification": {**_SUMMARY, "claim_count": len(report["claims"])}},
        claim_checks=[_CHECK],
    )
    stored = await repository.get(request.run_id)
    assert stored is not None and stored.claim_checks is None


@pytest.mark.parametrize(
    ("verdict", "wrong_total"),
    [
        ("supports", "contradicted_claim_count"),
        ("contradicts", "insufficient_claim_count"),
        ("insufficient", "unverifiable_claim_count"),
        ("unverifiable", "supported_claim_count"),
    ],
)
def test_workspace_omits_checks_with_inconsistent_verdict_totals(verdict, wrong_total) -> None:
    rows = [{**_CHECK, "verdict": verdict, "has_exact_quote": True}]
    summary = {**_SUMMARY, "unverifiable_claim_count": 0, wrong_total: 1}
    assert validated_claim_checks(rows, _REPORT, {"claim_verification": summary}) is None


def test_partial_checks_apply_contradiction_precedence_without_adding_a_missing_pair() -> None:
    report = {
        "claims": [
            {"id": "c", "evidence_ids": ["a", "b"]},
            {"id": "missing", "evidence_ids": ["b"]},
        ],
        "evidence": _REPORT["evidence"],
    }
    summary = {
        **_SUMMARY,
        "status": "partial",
        "claim_count": 2,
        "pair_count": 3,
        "verified_pair_count": 2,
        "contradicted_claim_count": 1,
    }
    checks = [
        {**_CHECK, "verdict": "supports", "has_exact_quote": True},
        {**_CHECK, "evidence_id": "b", "verdict": "contradicts", "has_exact_quote": True},
    ]
    assert validated_claim_checks(checks, report, {"claim_verification": summary}) == checks
    for field in (
        "supported_claim_count", "contradicted_claim_count",
        "insufficient_claim_count", "unverifiable_claim_count",
    ):
        changed = {**summary, field: summary.get(field, 0) + 1}
        assert validated_claim_checks(checks, report, {"claim_verification": changed}) is None


@pytest.mark.parametrize("bad_id", ["", "  ", 42, None, []])
def test_any_invalid_id_omits_detail_even_when_that_record_was_not_checked(bad_id) -> None:
    extra_source = {**_REPORT, "evidence": [*_REPORT["evidence"], {"id": bad_id}]}
    extra_claim = {**_REPORT, "claims": [*_REPORT["claims"], {"id": bad_id, "evidence_ids": []}]}
    summary = {**_SUMMARY, "claim_count": 2, "unverifiable_claim_count": 2}
    assert validated_claim_checks([_CHECK], extra_source, {"claim_verification": _SUMMARY}) is None
    assert validated_claim_checks([_CHECK], extra_claim, {"claim_verification": summary}) is None


def test_unknown_direct_citation_cannot_disappear_from_pair_validation() -> None:
    report = {**_REPORT, "claims": [{"id": "c", "evidence_ids": ["a", "unknown"]}]}
    assert validated_claim_checks([_CHECK], report, {"claim_verification": _SUMMARY}) is None
