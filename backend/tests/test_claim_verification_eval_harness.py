import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest

from abundance_research.application.claim_verification import (
    claim_content_sha256,
    verification_context,
)
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.claim_verification_eval_harness import (
    ClaimVerificationCandidateArtifact,
    ClaimVerificationEvalReport,
    ClaimVerificationEvalSuite,
    _main,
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


async def test_retired_live_gate_points_to_the_current_gate(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["eval", "--dataset", str(DATASET), "--model", "any"])
    with pytest.raises(SystemExit, match="verification_gate"):
        await _main()
