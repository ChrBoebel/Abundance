import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest

from abundance_research import claim_verification_eval_harness as harness
from abundance_research.adapters.verification import ClaimVerificationAgent
from abundance_research.application.claim_verification import (
    claim_content_sha256,
    verification_context,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.claim_verification_eval_harness import (
    VARIANTS,
    ClaimVerificationCandidateArtifact,
    ClaimVerificationEvalReport,
    ClaimVerificationEvalSuite,
    _main,
    compare_variants,
    decide_promotion,
    evaluate_legacy_baseline,
    evaluate_live_verifier,
    load_claim_verification_dataset,
    score_claim_verification,
)
from abundance_research.domain import (
    ClaimEvidenceVerification,
    Confidence,
    ResearchReport,
)
from abundance_research.observability import ModelUsage

DATASET = Path(__file__).parents[1] / "evals" / "claim-verification-cases.json"
BASELINE = (
    Path(__file__).parents[1]
    / "evals"
    / "baselines"
    / "claim-verification-legacy.json"
)
ACCEPTED_CANDIDATE = (
    Path(__file__).parents[1]
    / "evals"
    / "baselines"
    / "claim-verification-deepseek-v4-flash-v3.json"
)


def test_claim_verification_dataset_is_versioned_unique_and_balanced() -> None:
    dataset = load_claim_verification_dataset(DATASET)

    assert dataset.version == "2026-08-25.1"
    assert len(dataset.cases) == 12
    assert len({case.id for case in dataset.cases}) == 12
    assert len({case.category for case in dataset.cases}) == 10
    assert {case.expectation.verdict.value for case in dataset.cases} == {
        "supports",
        "contradicts",
        "insufficient",
        "unverifiable",
    }


def test_legacy_baseline_captures_citation_presence_failure() -> None:
    report = evaluate_legacy_baseline(load_claim_verification_dataset(DATASET))

    assert report.system == "legacy-citation-presence"
    assert report.pass_rate == 0
    failures = {failure for result in report.results for failure in result.failures}
    assert failures == {
        "wrong_verdict",
        "missing_expected_quote",
        "missing_expected_limitation",
    }


def test_committed_claim_verification_baseline_matches_fixture() -> None:
    expected = evaluate_legacy_baseline(load_claim_verification_dataset(DATASET))
    committed = ClaimVerificationEvalReport.model_validate_json(
        BASELINE.read_text(encoding="utf-8")
    )

    assert committed == expected


def test_accepted_deepseek_v4_flash_candidate_passes_promotion_gate() -> None:
    artifact = ClaimVerificationCandidateArtifact.model_validate_json(
        ACCEPTED_CANDIDATE.read_text(encoding="utf-8")
    )

    assert artifact.model_alias == "deepseek-v4-flash"
    assert artifact.model_revision == "deepseek/deepseek-v4-flash-0731"
    assert artifact.verifier_version == "claim-verification-v3"
    assert artifact.suite.dataset_version == "2026-08-25.1"
    assert artifact.suite.system == "live:deepseek-v4-flash"
    assert artifact.promotion.passed
    assert artifact.promotion.trial_count == 3
    assert artifact.promotion.candidate_mean_pass_rate == pytest.approx(8 / 9)
    assert artifact.promotion.candidate_minimum_pass_rate == pytest.approx(5 / 6)
    baseline = ClaimVerificationEvalReport.model_validate_json(
        BASELINE.read_text(encoding="utf-8")
    )
    assert decide_promotion(baseline, artifact.suite) == artifact.promotion


@pytest.mark.asyncio
async def test_offline_summary_separates_verdicts_quotes_and_complete_passes(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "claim_verification_eval_harness",
            "--dataset",
            str(DATASET),
            "--baseline",
            str(BASELINE),
            "--summarize",
            str(ACCEPTED_CANDIDATE),
        ],
    )
    assert await _main() == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["baseline"] == {
        "observations": 12,
        "correct_verdicts": 4,
        "bound_quotes": 0,
        "bound_quotes_with_expected_passage": 0,
        "passed": 0,
    }
    assert summary["candidate_total"] == {
        "observations": 36,
        "correct_verdicts": 33,
        "bound_quotes": 36,
        "bound_quotes_with_expected_passage": 36,
        "passed": 32,
    }
    trials = summary["candidate_trials"]
    assert [trial["correct_verdicts"] for trial in trials] == [12, 10, 11]
    assert [trial["passed"] for trial in trials] == [11, 10, 11]
    assert summary["candidate_failures"] == {
        "wrong_verdict": 3,
        "missing_expected_limitation": 1,
    }


def test_offline_counts_require_the_same_version_and_each_case_once() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    report = evaluate_legacy_baseline(dataset)
    report.results.reverse()
    assert report.counts(dataset)["correct_verdicts"] == 4
    report.dataset_version = "other"
    with pytest.raises(ValueError, match="dataset version"):
        report.counts(dataset)
    report.dataset_version = dataset.version
    report.results[-1] = report.results[0]
    with pytest.raises(ValueError, match="one result per fixture"):
        report.counts(dataset)


def reviewed_verification(case) -> ClaimEvidenceVerification:
    return ClaimEvidenceVerification(
        claim_id=case.claim.id,
        evidence_id=case.evidence.id,
        verdict=case.expectation.verdict,
        quote=case.evidence.excerpt,
        limitations=case.expectation.limitation_terms,
        confidence=Confidence.HIGH,
        claim_sha256=claim_content_sha256(case.claim),
        evidence_sha256=evidence_content_sha256(case.evidence),
        verifier_version="reviewed-fixture-v1",
    )


def test_score_accepts_bound_reviewed_verification() -> None:
    case = load_claim_verification_dataset(DATASET).cases[0]

    result = score_claim_verification(case, reviewed_verification(case))

    assert result.passed
    assert result.failures == []


def test_verbatim_quote_can_miss_the_expected_passage() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    report = evaluate_legacy_baseline(dataset)
    case = dataset.cases[0]
    verification = reviewed_verification(case)
    verification.quote = case.evidence.excerpt[:30]
    report.results[0] = score_claim_verification(case, verification)
    counts = report.counts(dataset)
    assert counts["bound_quotes"] == 1
    assert counts["bound_quotes_with_expected_passage"] == counts["passed"] == 0


@pytest.mark.asyncio
async def test_live_component_eval_scores_bound_verifier_outputs() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    cases_by_pair = {
        (case.claim.id, case.evidence.id): case for case in dataset.cases
    }

    class ReviewedFixtureVerifier:
        async def verify_claims(self, inquiry, report: ResearchReport, *, model):
            return [
                reviewed_verification(
                    cases_by_pair[(claim.id, evidence_id)]
                )
                for claim in report.claims
                for evidence_id in claim.evidence_ids
            ]

    report = await evaluate_live_verifier(
        dataset,
        ReviewedFixtureVerifier(),
        model="fixture",
    )

    assert report.pass_rate == 1


@pytest.mark.asyncio
async def test_live_component_eval_bounds_parallel_provider_calls() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    cases_by_pair = {
        (case.claim.id, case.evidence.id): case for case in dataset.cases
    }

    class TrackingVerifier:
        active = 0
        max_active = 0

        async def verify_claims(self, inquiry, report: ResearchReport, *, model):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0.005)
            self.active -= 1
            return [
                reviewed_verification(
                    cases_by_pair[(claim.id, evidence_id)]
                )
                for claim in report.claims
                for evidence_id in claim.evidence_ids
            ]

    verifier = TrackingVerifier()
    report = await evaluate_live_verifier(
        dataset,
        verifier,
        model="fixture",
        max_concurrency=2,
    )

    assert report.pass_rate == 1
    assert verifier.max_active == 2


def test_promotion_requires_repeatable_material_improvement() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    baseline = evaluate_legacy_baseline(dataset)
    passing = ClaimVerificationEvalReport(
        dataset_version=dataset.version,
        system="candidate",
        results=[
            score_claim_verification(case, reviewed_verification(case))
            for case in dataset.cases
        ],
    )
    suite = ClaimVerificationEvalSuite(
        dataset_version=dataset.version,
        system="candidate",
        trials=[passing, passing, passing],
    )

    decision = decide_promotion(baseline, suite)

    assert decision.passed
    assert decision.candidate_mean_pass_rate == 1
    assert decision.candidate_minimum_pass_rate == 1
    assert decision.trial_count == 3


def test_promotion_rejects_a_lucky_single_trial() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    baseline = evaluate_legacy_baseline(dataset)
    passing = ClaimVerificationEvalReport(
        dataset_version=dataset.version,
        system="candidate",
        results=[
            score_claim_verification(case, reviewed_verification(case))
            for case in dataset.cases
        ],
    )
    suite = ClaimVerificationEvalSuite(
        dataset_version=dataset.version,
        system="candidate",
        trials=[passing],
    )

    decision = decide_promotion(baseline, suite)

    assert not decision.passed
    assert "insufficient_trial_count" in decision.failure_codes


def test_promotion_rejects_a_regressing_trial() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    baseline = evaluate_legacy_baseline(dataset)
    passing = ClaimVerificationEvalReport(
        dataset_version=dataset.version,
        system="candidate",
        results=[
            score_claim_verification(case, reviewed_verification(case))
            for case in dataset.cases
        ],
    )
    failing = evaluate_legacy_baseline(dataset).model_copy(update={"system": "candidate"})
    suite = ClaimVerificationEvalSuite(
        dataset_version=dataset.version,
        system="candidate",
        trials=[passing, passing, failing],
    )

    decision = decide_promotion(baseline, suite)

    assert not decision.passed
    assert "minimum_pass_rate_below_gate" in decision.failure_codes


GERMAN = DATASET.with_name("claim-verification-cases-de.json")


class LabelClient:
    """Answer with the reviewed label unless a case is listed as wrong."""

    def __init__(self, dataset, wrong=(), failure=None):
        self.cases = {case.claim.statement: case for case in dataset.cases}
        self.wrong = wrong
        self.failure = failure
        self.requests = []

    async def complete(self, output_type, *, payload, reasoning, **options):
        case = self.cases[payload["claim"]]
        self.requests.append((case.id, reasoning["effort"]))
        await asyncio.sleep(0)
        if self.failure:
            raise self.failure
        number = next(
            int(key)
            for key, text in payload["sentences"].items()
            if case.expectation.quote_contains in text
        )
        verdict = case.expectation.verdict.value
        if (case.id, reasoning["effort"]) in self.wrong:
            verdict = "supports"
        decisive = verdict in {"supports", "contradicts"}
        return output_type(
            first_sentence=number,
            last_sentence=number,
            verdict=verdict,
            gap="none" if decisive else "scope",
        )

    def drain_usage(self, usage_key):
        return ModelUsage(output_tokens=50, model_calls=1, priced_calls=1, cost_usd=0.001)


def test_fixed_cases_and_their_baselines_are_unchanged() -> None:
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        for path in (DATASET, BASELINE, ACCEPTED_CANDIDATE)
    } == {
        "claim-verification-cases.json": "ea15278fb5bdd569",
        "claim-verification-legacy.json": "445189787f14ae33",
        "claim-verification-deepseek-v4-flash-v3.json": "b5a498afe6420f1c",
    }


def test_german_cases_are_long_separate_and_fully_visible_to_the_verifier() -> None:
    dataset = load_claim_verification_dataset(GERMAN)
    fixed = load_claim_verification_dataset(DATASET)
    assert dataset.version == "2026-12-24.de.1"
    assert len(dataset.cases) == 12
    assert not {case.id for case in dataset.cases} & {case.id for case in fixed.cases}
    for case in dataset.cases:
        assert len(case.claim.statement) >= 150
        excerpt = case.evidence.excerpt
        texts = [
            excerpt[start:end]
            for start, end in verification_context(case.claim.statement, excerpt)
        ]
        assert " ".join(texts) == excerpt
        assert sum(case.expectation.quote_contains in text for text in texts) == 1


async def compare(client, dataset, **options):
    return await compare_variants(
        dataset,
        client,
        model="deepseek-v4-flash",
        revision="fixture",
        dataset_sha256="0" * 64,
        variants={name: VARIANTS[name] for name in ("without-reasoning", "with-reasoning")},
        **options,
    )


async def test_comparison_pairs_the_same_cases_and_counts_false_support() -> None:
    dataset = load_claim_verification_dataset(GERMAN)
    client = LabelClient(
        dataset,
        wrong={("de-mice-humans-insufficient", "none"), ("de-forecast-unverifiable", "none")},
    )
    result = await compare(client, dataset, trials=2)
    assert result.complete
    assert result.summary["without-reasoning"]["false_supports"] == 4
    assert result.summary["without-reasoning"]["correct"] == 20
    assert result.summary["with-reasoning"]["correct_with_expected_passage"] == 24
    assert result.summary["with-reasoning"]["output_tokens"] == 1200
    assert result.paired == {
        "both_correct": 20,
        "only_without-reasoning": 0,
        "only_with-reasoning": 4,
        "neither": 0,
    }
    # Each setting goes first equally often, and a comparison never falls back.
    firsts = [
        next(effort for name, effort in client.requests if name == case.id)
        for case in dataset.cases
    ]
    assert firsts.count("none") == firsts.count("low") == 6
    assert len(client.requests) == 48
    saved = result.model_dump_json()
    assert not any(case.claim.statement in saved for case in dataset.cases)
    assert not any(case.evidence.excerpt[:40] in saved for case in dataset.cases)


async def test_comparison_stops_after_a_rate_limit_and_reports_it() -> None:
    dataset = load_claim_verification_dataset(GERMAN)
    client = LabelClient(
        dataset, failure=ResearchFailure(FailureCode.RATE_LIMITED, "public", retryable=True)
    )
    result = await compare(client, dataset, trials=3, max_concurrency=2)
    assert not result.complete
    assert len(client.requests) <= 2
    rows = result.summary["without-reasoning"]
    assert rows["with_verdict"] == rows["correct"] == 0


async def test_dry_run_states_the_call_limit_without_a_client(monkeypatch, capsys) -> None:
    def refuse():
        raise AssertionError("a dry run must not build a client")

    monkeypatch.setattr(harness, "configured_client", refuse)
    monkeypatch.setattr(
        sys,
        "argv",
        ["eval", "--dataset", str(GERMAN), "--compare", "deepseek-v4-flash", "--dry-run"],
    )
    assert await _main() == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["maximum_model_calls"] == 72
    assert plan["settings"]["without-reasoning"] == [
        {"max_tokens": 700, "reasoning": {"effort": "none"}}
    ]


async def test_fixed_gate_still_requires_the_removed_free_text_limitations() -> None:
    dataset = load_claim_verification_dataset(DATASET)
    report = await evaluate_live_verifier(
        dataset, ClaimVerificationAgent(LabelClient(dataset)), model="fixture"
    )
    # Twelve correct verdicts and passages are not twelve passes. This keeps the
    # old criterion visible instead of relaxing it for the new answer format.
    counts = report.counts(dataset)
    assert counts["correct_verdicts"] == 12
    assert counts["bound_quotes_with_expected_passage"] == 12
    assert counts["passed"] < 12
    assert {name for row in report.results for name in row.failures} == {
        "missing_expected_limitation"
    }


async def test_retired_live_gate_points_to_the_v5_gate(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["eval", "--dataset", str(DATASET), "--model", "any"])
    with pytest.raises(SystemExit, match="verification_gate"):
        await _main()
