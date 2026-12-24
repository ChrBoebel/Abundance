"""Reproducible quality-gate harness for Abundance research reports."""

from __future__ import annotations

import argparse
import asyncio
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError, model_validator

from abundance_research.adapters import ModelCatalog
from abundance_research.application.contracts import ResearchCommand
from abundance_research.bootstrap import build_research_engine
from abundance_research.domain import Inquiry, ResearchMode
from abundance_research.evaluation import (
    EvaluationCheck,
    MetricComparator,
    ReportEvaluation,
    evaluate_threshold,
)

FOCUS_SCOPE: Literal["summary-and-claims"] = "summary-and-claims"


class EvalExpectation(BaseModel):
    """Deterministic thresholds for one reference inquiry."""

    min_sources: int = Field(default=3, ge=1, le=50)
    min_claim_evidence_coverage: float = Field(default=0.8, ge=0, le=1)
    min_citation_integrity: float = Field(default=1.0, ge=0, le=1)
    min_evidence_utilization: float = Field(default=0.25, ge=0, le=1)
    min_challenged_claim_ratio: float = Field(default=0.2, ge=0, le=1)
    min_primary_source_ratio: float = Field(default=0.0, ge=0, le=1)
    min_source_domain_diversity: float = Field(default=0.2, ge=0, le=1)
    min_focus_term_coverage: float = Field(default=0.5, ge=0, le=1)
    max_unsupported_high_confidence_claims: int = Field(default=0, ge=0)
    max_duration_ms: int | None = Field(default=None, ge=1)
    max_cost_usd: float | None = Field(default=None, ge=0)


class EvalCase(BaseModel):
    """One versioned, domain-representative research inquiry."""

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    category: str = Field(min_length=2, max_length=80)
    inquiry: str = Field(min_length=10, max_length=2000)
    mode: ResearchMode = ResearchMode.BALANCED
    focus_terms: list[str] = Field(min_length=2, max_length=12)
    expectations: EvalExpectation = Field(default_factory=EvalExpectation)


class EvalDataset(BaseModel):
    """A bounded regression suite treated as a source-controlled fixture."""

    version: str
    cases: list[EvalCase] = Field(min_length=20, max_length=50)

    @model_validator(mode="after")
    def validate_unique_ids(self) -> EvalDataset:
        """Reject ambiguous case identifiers and insufficient domain breadth."""
        ids = [case.id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("eval case identifiers must be unique")
        if len({case.category for case in self.cases}) < 6:
            raise ValueError("eval dataset must cover at least six categories")
        return self


class FocusClaim(BaseModel):
    """Keep only the assertion, excluding notes, objections and references."""

    statement: str


class FocusReport(BaseModel):
    """Select the answer text from the structured public report."""

    summary: str
    claims: list[FocusClaim]


class EvalObservation(BaseModel):
    """Provider-independent output captured from one research run."""

    report: FocusReport
    evaluation: ReportEvaluation
    metrics: dict[str, Any] = Field(default_factory=dict)


class EvalResult(BaseModel):
    """Explain why one observation passed or failed its case contract."""

    case_id: str
    passed: bool
    failures: list[str] = Field(default_factory=list)
    focus_term_coverage: float = Field(ge=0, le=1)
    evaluation: ReportEvaluation
    checks: list[EvaluationCheck] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


def _measured_cost(metrics: dict[str, Any]) -> float | None:
    """Only compare complete prices. Legacy files can report a case total alone."""
    usage = metrics.get("usage")
    if not isinstance(usage, dict):
        return None
    if "model_calls" in usage or "priced_calls" in usage:
        calls, priced = usage.get("model_calls"), usage.get("priced_calls")
        if type(calls) is not int or type(priced) is not int or calls < 1 or calls != priced:
            return None
    cost = usage.get("cost_usd")
    if (
        not isinstance(cost, int | float)
        or isinstance(cost, bool)
        or not math.isfinite(cost)
        or cost < 0
    ):
        return None
    return float(cost)


def _measured_duration(metrics: dict[str, Any]) -> int | None:
    duration = metrics.get("duration_ms")
    return duration if type(duration) is int and duration >= 0 else None


class EvalRunReport(BaseModel):
    """Machine-readable comparison report for one or more model aliases."""

    dataset_version: str
    # Artifacts predating structured focus scoring have no scope marker.
    focus_scope: Literal["full-markdown", "summary-and-claims"] = "full-markdown"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    results_by_model: dict[str, list[EvalResult]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_cases(self) -> EvalRunReport:
        """Require one result per case in each nonempty model run."""
        for model, results in self.results_by_model.items():
            if not results or len({row.case_id for row in results}) != len(results):
                raise ValueError(f"expected nonempty, unique cases for {model}")
        return self

    def require_compatible(
        self, dataset_version: str, focus_scope: str, cases: dict[str, set[str]]
    ) -> None:
        """Validate a baseline against a planned or completed run."""
        if self.dataset_version != dataset_version:
            raise ValueError("candidate and baseline must use the same dataset version")
        if self.focus_scope != focus_scope:
            raise ValueError("focus scoring differs. Record a new baseline")
        if self.results_by_model.keys() != cases.keys():
            raise ValueError("candidate and baseline must contain the same model profiles")
        for model, results in self.results_by_model.items():
            if {row.case_id for row in results} != cases[model]:
                raise ValueError(
                    f"candidate and baseline must contain the same cases for {model}"
                )

    def pass_rate(self, model: str) -> float:
        """Return the fraction of cases meeting every deterministic threshold."""
        results = self.results_by_model.get(model, [])
        return sum(result.passed for result in results) / len(results) if results else 0.0

    def summarize(self, model: str) -> EvalModelSummary:
        """Aggregate one model's quality, failure, latency, and cost signals."""
        results = self.results_by_model.get(model, [])
        durations = sorted(
            duration
            for result in results
            if (duration := _measured_duration(result.metrics)) is not None
        )
        costs = [
            cost
            for result in results
            if (cost := _measured_cost(result.metrics)) is not None
        ]
        failures = Counter(
            failure
            for result in results
            for failure in result.failures
        )
        p95_index = max(0, math.ceil(len(durations) * 0.95) - 1)
        return EvalModelSummary(
            sample_count=len(results),
            passed_count=sum(result.passed for result in results),
            pass_rate=self.pass_rate(model),
            timed_cases=len(durations),
            priced_cases=len(costs),
            average_duration_ms=(
                sum(durations) / len(durations)
                if durations and len(durations) == len(results)
                else None
            ),
            p95_duration_ms=(
                durations[p95_index]
                if durations and len(durations) == len(results)
                else None
            ),
            total_cost_usd=sum(costs) if costs and len(costs) == len(results) else None,
            failure_counts=dict(sorted(failures.items())),
        )


class EvalModelSummary(BaseModel):
    """Release-relevant aggregates for one evaluated model profile."""

    sample_count: int = Field(ge=0)
    passed_count: int = Field(ge=0)
    timed_cases: int = Field(ge=0)
    priced_cases: int = Field(ge=0)
    pass_rate: float = Field(ge=0, le=1)
    average_duration_ms: float | None = Field(default=None, ge=0)
    p95_duration_ms: int | None = Field(default=None, ge=0)
    total_cost_usd: float | None = Field(default=None, ge=0)
    failure_counts: dict[str, int] = Field(default_factory=dict)


class EvalModelComparison(BaseModel):
    """Explain whether one model profile regressed from its accepted baseline."""

    model: str
    baseline: EvalModelSummary
    candidate: EvalModelSummary
    pass_rate_delta: float
    duration_increase_ratio: float | None = None
    cost_increase_ratio: float | None = None
    regressions: list[str] = Field(default_factory=list)
    unavailable_checks: list[str] = Field(default_factory=list)
    passed: bool


class EvalComparisonReport(BaseModel):
    """Machine-readable release gate against a previous eval artifact."""

    dataset_version: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    comparisons: dict[str, EvalModelComparison]
    passed: bool


def compare_eval_reports(
    candidate: EvalRunReport,
    baseline: EvalRunReport,
    *,
    max_pass_rate_drop: float = 0.0,
    max_duration_increase_ratio: float = 0.25,
    max_cost_increase_ratio: float = 0.25,
) -> EvalComparisonReport:
    """Compare like-for-like eval artifacts through explicit release budgets."""
    baseline.require_compatible(
        candidate.dataset_version,
        candidate.focus_scope,
        {
            model: {row.case_id for row in rows}
            for model, rows in candidate.results_by_model.items()
        },
    )
    _validate_budgets(
        max_pass_rate_drop,
        max_duration_increase_ratio,
        max_cost_increase_ratio,
    )

    comparisons: dict[str, EvalModelComparison] = {}
    for model in candidate.results_by_model:
        baseline_summary = baseline.summarize(model)
        candidate_summary = candidate.summarize(model)
        pass_rate_delta = candidate_summary.pass_rate - baseline_summary.pass_rate
        duration_increase = _increase_ratio(
            candidate_summary.average_duration_ms,
            baseline_summary.average_duration_ms,
        )
        cost_increase = _increase_ratio(
            candidate_summary.total_cost_usd,
            baseline_summary.total_cost_usd,
        )
        regressions: list[str] = []
        unavailable: list[str] = []
        if -pass_rate_delta > max_pass_rate_drop:
            regressions.append("pass_rate_regression")
        for metric, current, previous, budget in (
            ("duration", candidate_summary.average_duration_ms,
             baseline_summary.average_duration_ms, max_duration_increase_ratio),
            ("cost", candidate_summary.total_cost_usd,
             baseline_summary.total_cost_usd, max_cost_increase_ratio),
        ):
            if current is None or previous is None:
                unavailable.append(metric)
            # A zero baseline permits zero. Its increase ratio is undefined.
            elif current > previous * (1 + budget):
                regressions.append(metric + "_regression")
        comparisons[model] = EvalModelComparison(
            model=model,
            baseline=baseline_summary,
            candidate=candidate_summary,
            pass_rate_delta=pass_rate_delta,
            duration_increase_ratio=duration_increase,
            cost_increase_ratio=cost_increase,
            regressions=regressions,
            unavailable_checks=unavailable,
            passed=not regressions and not unavailable,
        )
    return EvalComparisonReport(
        dataset_version=candidate.dataset_version,
        comparisons=comparisons,
        passed=all(comparison.passed for comparison in comparisons.values()),
    )


def _validate_budgets(*budgets: float) -> None:
    if any(not math.isfinite(value) or value < 0 for value in budgets):
        raise ValueError("regression budgets must be finite and non-negative")


def _increase_ratio(candidate: float | None, baseline: float | None) -> float | None:
    if candidate is None or baseline is None or baseline == 0:
        return None
    return candidate / baseline - 1


def load_dataset(path: Path) -> EvalDataset:
    """Load and validate a versioned JSON dataset."""
    return EvalDataset.model_validate_json(path.read_text(encoding="utf-8"))


def score_observation(case: EvalCase, observation: EvalObservation) -> EvalResult:
    """Score relevance, evidence structure, latency, and known provider cost."""
    expectation = case.expectations
    evaluation = observation.evaluation
    normalized_content = "\n".join(
        [observation.report.summary, *(claim.statement for claim in observation.report.claims)]
    ).casefold()
    matched_terms = sum(term.casefold() in normalized_content for term in case.focus_terms)
    focus_coverage = matched_terms / len(case.focus_terms)
    checks = [
        evaluate_threshold(
            "total_sources",
            evaluation.total_sources,
            MetricComparator.AT_LEAST,
            expectation.min_sources,
            "insufficient_sources",
        ),
        evaluate_threshold(
            "claim_evidence_coverage",
            evaluation.claim_evidence_coverage,
            MetricComparator.AT_LEAST,
            expectation.min_claim_evidence_coverage,
            "insufficient_claim_evidence_coverage",
        ),
        evaluate_threshold(
            "citation_integrity",
            evaluation.citation_integrity,
            MetricComparator.AT_LEAST,
            expectation.min_citation_integrity,
            "insufficient_citation_integrity",
        ),
        evaluate_threshold(
            "evidence_utilization",
            evaluation.evidence_utilization,
            MetricComparator.AT_LEAST,
            expectation.min_evidence_utilization,
            "insufficient_evidence_utilization",
        ),
        evaluate_threshold(
            "challenged_claim_ratio",
            evaluation.challenged_claim_ratio,
            MetricComparator.AT_LEAST,
            expectation.min_challenged_claim_ratio,
            "insufficient_counterevidence",
        ),
        evaluate_threshold(
            "primary_source_ratio",
            evaluation.primary_source_ratio,
            MetricComparator.AT_LEAST,
            expectation.min_primary_source_ratio,
            "insufficient_primary_sources",
        ),
        evaluate_threshold(
            "source_domain_diversity",
            evaluation.source_domain_diversity,
            MetricComparator.AT_LEAST,
            expectation.min_source_domain_diversity,
            "insufficient_source_diversity",
        ),
        evaluate_threshold(
            "broken_evidence_links",
            evaluation.broken_evidence_links,
            MetricComparator.EXACTLY,
            0,
            "broken_evidence_links",
        ),
        evaluate_threshold(
            "unsupported_high_confidence_claims",
            evaluation.unsupported_high_confidence_claims,
            MetricComparator.AT_MOST,
            expectation.max_unsupported_high_confidence_claims,
            "unsupported_high_confidence_claims",
        ),
        evaluate_threshold(
            "focus_term_coverage",
            focus_coverage,
            MetricComparator.AT_LEAST,
            expectation.min_focus_term_coverage,
            "insufficient_topic_focus",
        ),
    ]
    duration = _measured_duration(observation.metrics)
    if expectation.max_duration_ms is not None:
        checks.append(
            evaluate_threshold(
                "duration_ms",
                duration,
                MetricComparator.AT_MOST,
                expectation.max_duration_ms,
                "duration_budget_exceeded" if duration is not None else "duration_unavailable",
            )
        )
    cost = _measured_cost(observation.metrics)
    if expectation.max_cost_usd is not None:
        checks.append(
            evaluate_threshold(
                "cost_usd",
                cost,
                MetricComparator.AT_MOST,
                expectation.max_cost_usd,
                "cost_budget_exceeded" if cost is not None else "cost_unavailable",
            )
        )
    failures = [check.failure_code for check in checks if not check.passed]
    return EvalResult(
        case_id=case.id,
        passed=not failures,
        failures=failures,
        focus_term_coverage=focus_coverage,
        evaluation=evaluation,
        checks=checks,
        metrics=observation.metrics,
    )


async def run_live_case(case: EvalCase, model: str) -> EvalResult:
    """Execute a case with configured providers and retain only public output."""
    engine = build_research_engine()
    inquiry = Inquiry(question=case.inquiry, mode=case.mode)
    command = ResearchCommand(
        run_id=f"eval-{uuid4().hex}",
        inquiry=inquiry,
        model=model,
        mode=case.mode,
    )
    report: FocusReport | None = None
    evaluation: ReportEvaluation | None = None
    metrics: dict[str, Any] = {}
    async for event in engine.stream(command):
        if event.type == "report.completed":
            report = FocusReport.model_validate(event.data.get("report"))
            evaluation = ReportEvaluation.model_validate(event.data.get("evaluation", {}))
        elif event.type == "run.metrics":
            metrics = dict(event.data.get("metrics", {}))
        elif event.type == "run.failed":
            raise RuntimeError(f"Eval run failed with {event.data.get('code', 'unknown')}")
    if evaluation is None or report is None:
        raise RuntimeError("Eval run completed without a report evaluation")
    return score_observation(
        case,
        EvalObservation(report=report, evaluation=evaluation, metrics=metrics),
    )


async def run_live_dataset(
    dataset: EvalDataset,
    models: list[str],
    *,
    limit: int | None = None,
) -> EvalRunReport:
    """Run model variants sequentially to keep cost and rate limits explicit."""
    selected_cases = dataset.cases[:limit] if limit is not None else dataset.cases
    results: dict[str, list[EvalResult]] = {}
    for model in models:
        results[model] = [await run_live_case(case, model) for case in selected_cases]
    return EvalRunReport(
        dataset_version=dataset.version, focus_scope=FOCUS_SCOPE, results_by_model=results
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line contract used locally and in CI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument(
        "--validate-only", action="store_true", help="Check the planned run without provider calls"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--models", nargs="+", choices=ModelCatalog.aliases(), help="Run billable evaluations"
    )
    mode.add_argument(
        "--candidate", type=Path, help="Compare a saved run offline against --baseline"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-pass-rate", type=float, default=0.9)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--comparison-output", type=Path)
    parser.add_argument("--max-pass-rate-drop", type=float, default=0.0)
    parser.add_argument("--max-duration-increase-ratio", type=float, default=0.25)
    parser.add_argument("--max-cost-increase-ratio", type=float, default=0.25)
    return parser


def _read_report(path: Path) -> EvalRunReport:
    try:
        return EvalRunReport.model_validate_json(path.read_bytes())
    except ValidationError as exc:
        raise ValueError(f"{path} is not a valid end-to-end evaluation report") from exc


async def _main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not 0 <= args.min_pass_rate <= 1:
        parser.error("--min-pass-rate must be between 0 and 1")
    if (args.candidate or args.comparison_output) and not args.baseline:
        parser.error("--candidate and --comparison-output require --baseline")
    if args.candidate and (
        args.validate_only or args.dataset or args.limit is not None or args.output
    ):
        parser.error("--candidate cannot be combined with live-run or validation options")
    if not args.candidate and not args.models and (args.baseline or not args.validate_only):
        parser.error("provide --models for a live run or --candidate for an offline comparison")

    candidate_path = args.candidate or args.output or Path("evals/results/latest.json")
    comparison_path = args.comparison_output or candidate_path.with_name(
        f"{candidate_path.stem}-comparison.json"
    )
    try:
        _validate_budgets(
            args.max_pass_rate_drop,
            args.max_duration_increase_ratio,
            args.max_cost_increase_ratio,
        )
        baseline = _read_report(args.baseline) if args.baseline else None
        paths = (args.baseline, candidate_path, comparison_path)
        if baseline and len({path.resolve() for path in paths}) != 3:
            parser.error("baseline, candidate and comparison must use separate files")
        if args.candidate:
            report = _read_report(candidate_path)
        else:
            dataset_path = args.dataset or Path("evals/reference-cases.json")
            dataset = load_dataset(dataset_path)
            if args.limit is not None and not 1 <= args.limit <= len(dataset.cases):
                parser.error(f"--limit must be between 1 and {len(dataset.cases)}")
            if args.models and len(set(args.models)) != len(args.models):
                parser.error("--models must contain distinct aliases")
            outputs = [candidate_path, comparison_path] if baseline else [candidate_path]
            if any(path.resolve() == dataset_path.resolve() or path.is_dir() for path in outputs):
                parser.error("choose output files separate from the dataset")
            if baseline:
                ids = {case.id for case in dataset.cases[:args.limit]}
                baseline.require_compatible(
                    dataset.version, FOCUS_SCOPE, {model: ids for model in args.models}
                )
                for model in args.models:
                    summary = baseline.summarize(model)
                    if summary.total_cost_usd is None or summary.average_duration_ms is None:
                        parser.error("baseline requires a price and duration for every case")
            if args.validate_only:
                return 0
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if baseline:
        comparison_path.parent.mkdir(parents=True, exist_ok=True)
    if not args.candidate:
        candidate_path.parent.mkdir(parents=True, exist_ok=True)
        report = await run_live_dataset(dataset, args.models, limit=args.limit)
        candidate_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    passed = all(report.pass_rate(model) >= args.min_pass_rate for model in report.results_by_model)
    if baseline:
        try:
            comparison = compare_eval_reports(
                report,
                baseline,
                max_pass_rate_drop=args.max_pass_rate_drop,
                max_duration_increase_ratio=args.max_duration_increase_ratio,
                max_cost_increase_ratio=args.max_cost_increase_ratio,
            )
        except ValueError as exc:
            parser.error(str(exc))
        comparison_path.write_text(
            comparison.model_dump_json(indent=2),
            encoding="utf-8",
        )
        passed = passed and comparison.passed
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
