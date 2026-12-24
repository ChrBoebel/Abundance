import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from abundance_research import eval_harness
from abundance_research.eval_harness import (
    FOCUS_SCOPE,
    EvalObservation,
    EvalResult,
    EvalRunReport,
    FocusClaim,
    FocusReport,
    compare_eval_reports,
    load_dataset,
    score_observation,
)
from abundance_research.evaluation import ReportEvaluation
from abundance_research.events import ResearchEvent

DATASET = Path(__file__).parents[1] / "evals" / "reference-cases.json"
MODEL = "deepseek-v4.1-flash-1214"


def test_reference_dataset_is_bounded_unique_and_cross_domain() -> None:
    dataset = load_dataset(DATASET)

    assert len(dataset.cases) == 30
    assert len({case.id for case in dataset.cases}) == 30
    assert len({case.category for case in dataset.cases}) >= 10


def test_eval_score_explains_quality_gate_failures() -> None:
    case = load_dataset(DATASET).cases[0]
    observation = EvalObservation(
        report=FocusReport(
            summary="Wärmepumpe Gasheizung", claims=[FocusClaim(statement="Lebenszyklus Emission")]
        ),
        evaluation=ReportEvaluation(
            total_claims=5,
            total_sources=6,
            claim_evidence_coverage=1,
            citation_integrity=1,
            evidence_utilization=0.75,
            challenged_claim_ratio=0.4,
            primary_source_ratio=0.5,
            source_domain_diversity=0.5,
            broken_evidence_links=0,
        ),
        metrics={"duration_ms": 1000, "usage": {"cost_usd": 0.01}},
    )

    result = score_observation(case, observation)

    assert result.passed
    assert result.failures == []
    assert result.focus_term_coverage == 1
    assert result.checks
    assert all(check.passed for check in result.checks)


def test_eval_score_rejects_uncited_off_topic_output() -> None:
    case = load_dataset(DATASET).cases[0]
    observation = EvalObservation(
        report=FocusReport(summary="A generic answer without the requested concepts.", claims=[]),
        evaluation=ReportEvaluation(
            total_claims=3,
            total_sources=1,
            claim_evidence_coverage=0,
            citation_integrity=0,
            evidence_utilization=0,
            challenged_claim_ratio=0,
            primary_source_ratio=0,
            source_domain_diversity=0,
            broken_evidence_links=2,
            unsupported_high_confidence_claims=1,
        ),
        metrics={"duration_ms": 500000, "usage": {"cost_usd": 10}},
    )

    result = score_observation(case, observation)

    assert not result.passed
    assert "insufficient_sources" in result.failures
    assert "broken_evidence_links" in result.failures
    assert "insufficient_citation_integrity" in result.failures
    assert "unsupported_high_confidence_claims" in result.failures
    assert "insufficient_topic_focus" in result.failures
    assert "duration_budget_exceeded" in result.failures
    assert "cost_budget_exceeded" in result.failures


def _result(
    case_id: str,
    *,
    passed: bool,
    duration_ms: int,
    cost_usd: float,
) -> EvalResult:
    return EvalResult(
        case_id=case_id,
        passed=passed,
        failures=[] if passed else ["insufficient_topic_focus"],
        focus_term_coverage=1 if passed else 0,
        evaluation=ReportEvaluation(),
        metrics={"duration_ms": duration_ms, "usage": {"cost_usd": cost_usd}},
    )


def test_eval_report_compares_candidate_to_like_for_like_baseline() -> None:
    baseline = EvalRunReport(
        dataset_version="2026-08",
        results_by_model={
            "mercury": [
                _result("case-a", passed=True, duration_ms=100, cost_usd=1),
                _result("case-b", passed=True, duration_ms=100, cost_usd=1),
            ]
        },
    )
    candidate = EvalRunReport(
        dataset_version="2026-08",
        results_by_model={
            "mercury": [
                _result("case-a", passed=True, duration_ms=150, cost_usd=1.5),
                _result("case-b", passed=False, duration_ms=150, cost_usd=1.5),
            ]
        },
    )

    comparison = compare_eval_reports(candidate, baseline)

    model = comparison.comparisons["mercury"]
    assert not comparison.passed
    assert model.pass_rate_delta == -0.5
    assert model.duration_increase_ratio == 0.5
    assert model.cost_increase_ratio == 0.5
    assert model.regressions == [
        "pass_rate_regression",
        "duration_regression",
        "cost_regression",
    ]
    assert model.candidate.failure_counts == {"insufficient_topic_focus": 1}


def test_eval_report_rejects_non_comparable_case_sets() -> None:
    baseline = EvalRunReport(
        dataset_version="2026-08",
        results_by_model={
            "mercury": [_result("case-a", passed=True, duration_ms=100, cost_usd=1)]
        },
    )
    candidate = EvalRunReport(
        dataset_version="2026-08",
        results_by_model={
            "mercury": [_result("case-b", passed=True, duration_ms=100, cost_usd=1)]
        },
    )

    try:
        compare_eval_reports(candidate, baseline)
    except ValueError as exc:
        assert "same cases" in str(exc)
    else:
        raise AssertionError("comparison accepted mismatched eval cases")


@pytest.mark.parametrize("field", ["cost", "duration"])
def test_comparison_refuses_partial_measurements_in_either_run(field):
    full = EvalRunReport(dataset_version="1", results_by_model={MODEL: [
        _result(name, passed=True, duration_ms=100, cost_usd=1) for name in ("a", "b")
    ]})
    partial = full.model_copy(deep=True)
    metrics = partial.results_by_model[MODEL][0].metrics
    if field == "cost":
        metrics["usage"].update(model_calls=2, priced_calls=1)
        assert partial.summarize(MODEL).priced_cases == 1
        assert partial.summarize(MODEL).total_cost_usd is None
    else:
        del metrics["duration_ms"]
        assert partial.summarize(MODEL).timed_cases == 1
        assert partial.summarize(MODEL).average_duration_ms is None
    for a, b in ((full, partial), (partial, full)):
        comparison = compare_eval_reports(a, b)
        assert not comparison.passed
        assert comparison.comparisons[MODEL].unavailable_checks == [field]
        assert not comparison.comparisons[MODEL].regressions


def test_zero_baseline_permits_only_a_zero_candidate():
    free = EvalRunReport(dataset_version="1", results_by_model={MODEL: [
        _result("a", passed=True, duration_ms=0, cost_usd=0)
    ]})
    assert compare_eval_reports(free, free).passed
    paid = free.model_copy(deep=True)
    paid.results_by_model[MODEL][0].metrics["usage"]["cost_usd"] = 0.001
    comparison = compare_eval_reports(paid, free).comparisons[MODEL]
    assert not comparison.passed
    assert comparison.cost_increase_ratio is None
    assert comparison.regressions == ["cost_regression"]


@pytest.mark.parametrize("charge", [None, True, float("nan"), -1, "free"])
def test_absolute_budget_requires_a_valid_price(charge):
    observation = EvalObservation(
        report=FocusReport(summary="Example", claims=[]),
        evaluation=ReportEvaluation(),
        metrics={"usage": {"cost_usd": charge}},
    )
    result = score_observation(load_dataset(DATASET).cases[0], observation)
    assert "cost_unavailable" in result.failures
    assert "cost_budget_exceeded" not in result.failures


async def test_live_case_ignores_focus_terms_outside_summary_and_claims(monkeypatch):
    class Engine:
        async def stream(self, command):
            yield ResearchEvent(
                type="report.completed",
                message="Complete",
                data={
                    "content": "## Quellen\nWärmepumpe Gasheizung Lebenszyklus Emission",
                    "report": {
                        "title": "Wärmepumpe",
                        "summary": "A generic answer",
                        "claims": [{"statement": "An unrelated claim", "uncertainty_notes": ["Emission"]}],
                        "evidence": [{"title": "Lebenszyklus", "url": "https://example.org/Gasheizung"}],
                    },
                    "evaluation": {},
                },
            )

    monkeypatch.setattr(eval_harness, "build_research_engine", Engine)
    result = await eval_harness.run_live_case(load_dataset(DATASET).cases[0], MODEL)
    assert result.focus_term_coverage == 0
    assert "insufficient_topic_focus" in result.failures


def _saved_run():
    dataset = load_dataset(DATASET)
    row = _result(dataset.cases[0].id, passed=True, duration_ms=100, cost_usd=1)
    return EvalRunReport(
        dataset_version=dataset.version, focus_scope=FOCUS_SCOPE, results_by_model={MODEL: [row]}
    ).model_dump(mode="json")


@pytest.mark.parametrize(
    "problem",
    ["missing", "malformed", "version", "model", "cases", "duplicate", "legacy", "overlap", "unpriced"],
)
async def test_preflight_rejects_unusable_baseline_before_live_calls(
    problem, tmp_path, monkeypatch, capsys
):
    baseline = tmp_path / "baseline.json"
    output = tmp_path / "candidate.json"
    data = _saved_run()
    rows = data["results_by_model"]
    if problem == "version":
        data["dataset_version"] = "older"
    elif problem == "model":
        rows["other"] = rows.pop(MODEL)
    elif problem == "cases":
        rows[MODEL][0]["case_id"] = "different-case"
    elif problem == "duplicate":
        rows[MODEL] *= 2
    elif problem == "legacy":
        del data["focus_scope"]
    elif problem == "unpriced":
        del rows[MODEL][0]["metrics"]["usage"]
    elif problem == "overlap":
        output = baseline
    if problem != "missing":
        baseline.write_text("{" if problem == "malformed" else json.dumps(data))

    live = AsyncMock(side_effect=AssertionError("unexpected provider call"))
    monkeypatch.setattr(eval_harness, "run_live_dataset", live)
    monkeypatch.setattr("sys.argv", [
        "eval", "--models", MODEL, "--dataset", str(DATASET), "--limit", "1",
        "--baseline", str(baseline), "--output", str(output),
    ])
    with pytest.raises(SystemExit) as exc:
        await eval_harness._main()
    assert exc.value.code == 2
    assert "error:" in capsys.readouterr().err
    live.assert_not_awaited()
    assert not (tmp_path / "candidate.json").exists()


async def test_record_first_baseline_check_plan_and_replay_saved_candidate(tmp_path, monkeypatch):
    baseline = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    comparison = tmp_path / "comparison.json"
    live = AsyncMock(return_value=_result(
        load_dataset(DATASET).cases[0].id, passed=True, duration_ms=100, cost_usd=1
    ))
    monkeypatch.setattr(eval_harness, "run_live_case", live)
    plan = ["eval", "--models", MODEL, "--dataset", str(DATASET), "--limit", "1"]
    monkeypatch.setattr("sys.argv", [*plan, "--output", str(baseline)])
    assert await eval_harness._main() == 0
    assert json.loads(baseline.read_text())["focus_scope"] == FOCUS_SCOPE
    assert live.await_count == 1
    plan.extend(["--baseline", str(baseline), "--output", str(candidate)])
    monkeypatch.setattr("sys.argv", [*plan, "--validate-only"])
    assert await eval_harness._main() == 0
    assert live.await_count == 1
    assert not candidate.exists()
    monkeypatch.setattr("sys.argv", plan)
    assert await eval_harness._main() == 0
    assert live.await_count == 2
    assert json.loads((tmp_path / "candidate-comparison.json").read_text())["passed"]

    monkeypatch.chdir(tmp_path)  # Offline comparisons need no reference dataset on disk.
    live.side_effect = AssertionError("unexpected provider call")
    saved = json.loads(candidate.read_text())
    saved["results_by_model"][MODEL][0]["metrics"]["duration_ms"] = 150
    candidate.write_text(json.dumps(saved))
    monkeypatch.setattr("sys.argv", [
        "eval", "--candidate", str(candidate), "--baseline", str(baseline),
        "--comparison-output", str(comparison),
    ])
    assert await eval_harness._main() == 1
    assert json.loads(comparison.read_text())["comparisons"][MODEL]["regressions"] == [
        "duration_regression"
    ]


async def test_offline_comparison_accepts_two_legacy_reports_but_rejects_mixed_scopes(
    tmp_path, monkeypatch, capsys
):
    baseline = tmp_path / "legacy.json"
    candidate = tmp_path / "candidate.json"
    saved = _saved_run()
    del saved["focus_scope"]
    baseline.write_text(json.dumps(saved))
    candidate.write_text(json.dumps(saved))
    monkeypatch.setattr("sys.argv", [
        "eval", "--candidate", str(candidate), "--baseline", str(baseline)
    ])
    assert await eval_harness._main() == 0
    candidate.write_text(json.dumps(_saved_run()))
    with pytest.raises(SystemExit) as exc:
        await eval_harness._main()
    assert exc.value.code == 2
    assert "focus scoring differs" in capsys.readouterr().err
