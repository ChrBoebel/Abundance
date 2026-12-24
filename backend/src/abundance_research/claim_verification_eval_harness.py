"""Reproducible capability evaluation for claim verification."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any, Protocol

from pydantic import BaseModel, Field, model_validator

from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.adapters.verification import (
    DEFAULT_ATTEMPTS,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    WITH_REASONING,
    WITHOUT_REASONING,
    Attempt,
    ClaimVerificationAgent,
    StructuredModelClient,
    StructuredOutput,
    VerdictDraft,
    refuses_all_calls,
)
from abundance_research.application.claim_verification import claim_content_sha256
from abundance_research.application.contracts import ClaimVerificationModel
from abundance_research.application.errors import ResearchFailure
from abundance_research.application.evidence_assessment import (
    bind_exact_quote,
    evidence_content_sha256,
)
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationVerdict,
    Confidence,
    EvidenceRecord,
    Inquiry,
    ResearchReport,
)
from abundance_research.observability import ModelUsage
from abundance_research.settings import AbundanceSettings

# Single attempts isolate the setting. The staged variant is the ADR 0005 order.
VARIANTS: dict[str, tuple[Attempt, ...]] = {
    "without-reasoning": (WITHOUT_REASONING,),
    "with-reasoning": (WITH_REASONING,),
    "staged": DEFAULT_ATTEMPTS,
}


class ClaimVerificationExpectation(BaseModel):
    """Reviewed semantic expectation for one claim/evidence pair."""

    verdict: ClaimVerificationVerdict
    quote_contains: str = Field(min_length=3, max_length=500)
    limitation_terms: list[str] = Field(default_factory=list, max_length=5)


class ClaimVerificationEvalCase(BaseModel):
    """One versioned claim/evidence fixture."""

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    category: str = Field(min_length=2, max_length=80)
    inquiry: str = Field(min_length=3, max_length=2000)
    claim: Claim
    evidence: EvidenceRecord
    expectation: ClaimVerificationExpectation

    @model_validator(mode="after")
    def require_bound_fixture(self) -> ClaimVerificationEvalCase:
        """Ensure the fixture itself uses the claim's admitted citation."""
        if self.evidence.id not in self.claim.evidence_ids:
            raise ValueError("claim verification fixture must cite its evidence")
        return self


class ClaimVerificationEvalDataset(BaseModel):
    """Cross-domain golden dataset for semantic citation checks."""

    version: str
    cases: list[ClaimVerificationEvalCase] = Field(min_length=10, max_length=60)

    @model_validator(mode="after")
    def validate_dataset(self) -> ClaimVerificationEvalDataset:
        """Reject duplicates, narrow domains, and missing verdict classes."""
        ids = [case.id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("claim verification case identifiers must be unique")
        if len({case.category for case in self.cases}) < 6:
            raise ValueError("claim verification dataset must cover at least six categories")
        verdicts = {case.expectation.verdict for case in self.cases}
        if verdicts != set(ClaimVerificationVerdict):
            raise ValueError("claim verification dataset must cover every verdict")
        return self


class ClaimVerificationEvalResult(BaseModel):
    """Explain failed dimensions for one claim/evidence fixture."""

    case_id: str
    passed: bool
    failures: list[str] = Field(default_factory=list)
    observed_verdict: ClaimVerificationVerdict | None = None
    has_bound_quote: bool = False
    missing_limitation_terms: list[str] = Field(default_factory=list)


class ClaimVerificationEvalReport(BaseModel):
    """One deterministic baseline or stochastic candidate trial."""

    dataset_version: str
    system: str
    results: list[ClaimVerificationEvalResult]

    @property
    def pass_rate(self) -> float:
        """Return the fraction of cases passing every reviewed dimension."""
        return sum(result.passed for result in self.results) / len(self.results)

    def counts(self, dataset: ClaimVerificationEvalDataset) -> dict[str, int]:
        """Compare stored verdicts to labels and count recorded quote and pass checks."""
        expected = {case.id: case.expectation.verdict for case in dataset.cases}
        if self.dataset_version != dataset.version:
            raise ValueError("report and fixtures must use the same dataset version")
        if (
            len(self.results) != len(expected)
            or {row.case_id for row in self.results} != expected.keys()
        ):
            raise ValueError("expected exactly one result per fixture")
        return {
            "observations": len(self.results),
            "correct_verdicts": sum(
                row.observed_verdict is expected[row.case_id] for row in self.results
            ),
            "bound_quotes": sum(row.has_bound_quote for row in self.results),
            "bound_quotes_with_expected_passage": sum(
                row.has_bound_quote and "missing_expected_quote" not in row.failures
                for row in self.results
            ),
            "passed": sum(row.passed for row in self.results),
        }


class ClaimVerificationEvalSuite(BaseModel):
    """Repeated candidate trials used to guard against lucky single runs."""

    dataset_version: str
    system: str
    trials: list[ClaimVerificationEvalReport] = Field(min_length=1, max_length=10)

    @property
    def mean_pass_rate(self) -> float:
        """Return the arithmetic mean across repeated candidate trials."""
        return sum(trial.pass_rate for trial in self.trials) / len(self.trials)

    @property
    def minimum_pass_rate(self) -> float:
        """Return the weakest trial to expose stochastic regressions."""
        return min(trial.pass_rate for trial in self.trials)

    @property
    def failure_signatures(self) -> dict[str, int]:
        """Count stable failure codes across every trial."""
        return dict(
            Counter(
                failure
                for trial in self.trials
                for result in trial.results
                for failure in result.failures
            )
        )


class ClaimVerificationPromotionDecision(BaseModel):
    """Explain whether the candidate is measurably safer than the baseline."""

    passed: bool
    baseline_pass_rate: float
    candidate_mean_pass_rate: float
    candidate_minimum_pass_rate: float
    trial_count: int
    required_trial_count: int
    required_mean_pass_rate: float
    required_minimum_pass_rate: float
    failure_codes: list[str] = Field(default_factory=list)


class ClaimVerificationCandidateArtifact(BaseModel):
    """Machine-readable candidate trials and their promotion decision."""

    model_alias: str
    model_revision: str
    verifier_version: str
    suite: ClaimVerificationEvalSuite
    promotion: ClaimVerificationPromotionDecision

    def summarize(
        self,
        dataset: ClaimVerificationEvalDataset,
        baseline: ClaimVerificationEvalReport,
    ) -> dict[str, object]:
        """Summarize saved case results without invoking or rescoring a model."""
        if self.suite.dataset_version != dataset.version:
            raise ValueError("suite and fixtures must use the same dataset version")
        if any(trial.system != self.suite.system for trial in self.suite.trials):
            raise ValueError("candidate trials must use the same system")
        trials = [trial.counts(dataset) for trial in self.suite.trials]
        return {
            "dataset_version": dataset.version,
            "baseline_system": baseline.system,
            "baseline": baseline.counts(dataset),
            "model_revision": self.model_revision,
            "verifier_version": self.verifier_version,
            "candidate_trials": trials,
            "candidate_total": {
                key: sum(trial[key] for trial in trials) for key in trials[0]
            },
            "candidate_failures": self.suite.failure_signatures,
            "candidate_mean_pass_rate": self.suite.mean_pass_rate,
            "candidate_minimum_pass_rate": self.suite.minimum_pass_rate,
        }


def load_claim_verification_dataset(path: Path) -> ClaimVerificationEvalDataset:
    """Load and validate the source-controlled golden dataset."""
    return ClaimVerificationEvalDataset.model_validate_json(path.read_text(encoding="utf-8"))


def score_claim_verification(
    case: ClaimVerificationEvalCase,
    verification: ClaimEvidenceVerification,
) -> ClaimVerificationEvalResult:
    """Score semantic verdict, provenance hashes, quote binding, and limitations."""
    failures: list[str] = []
    if verification.claim_id != case.claim.id:
        failures.append("wrong_claim_id")
    if verification.evidence_id != case.evidence.id:
        failures.append("wrong_evidence_id")
    if verification.verdict is not case.expectation.verdict:
        failures.append("wrong_verdict")
    if verification.claim_sha256 != claim_content_sha256(case.claim):
        failures.append("wrong_claim_hash")
    if verification.evidence_sha256 != evidence_content_sha256(case.evidence):
        failures.append("wrong_evidence_hash")
    if verification.quote != bind_exact_quote(case.evidence, verification.quote):
        failures.append("unbound_quote")
    if verification.quote is None or (
        case.expectation.quote_contains.casefold()
        not in verification.quote.casefold()
    ):
        failures.append("missing_expected_quote")
    limitations = " ".join(verification.limitations).casefold()
    missing_limitation_terms = [
        term
        for term in case.expectation.limitation_terms
        if term.casefold() not in limitations
    ]
    if missing_limitation_terms:
        failures.append("missing_expected_limitation")
    return ClaimVerificationEvalResult(
        case_id=case.id,
        passed=not failures,
        failures=failures,
        observed_verdict=verification.verdict,
        has_bound_quote=(
            verification.quote is not None
            and verification.quote == bind_exact_quote(case.evidence, verification.quote)
        ),
        missing_limitation_terms=missing_limitation_terms,
    )


def legacy_verification(case: ClaimVerificationEvalCase) -> ClaimEvidenceVerification:
    """Represent the previous citation-present-equals-supported heuristic."""
    return ClaimEvidenceVerification(
        claim_id=case.claim.id,
        evidence_id=case.evidence.id,
        verdict=ClaimVerificationVerdict.SUPPORTS,
        quote=None,
        confidence=Confidence.LOW,
        claim_sha256=claim_content_sha256(case.claim),
        evidence_sha256=evidence_content_sha256(case.evidence),
        verifier_version="legacy-citation-presence",
    )


def evaluate_legacy_baseline(
    dataset: ClaimVerificationEvalDataset,
) -> ClaimVerificationEvalReport:
    """Capture failures produced by citation-presence heuristics."""
    return ClaimVerificationEvalReport(
        dataset_version=dataset.version,
        system="legacy-citation-presence",
        results=[
            score_claim_verification(case, legacy_verification(case))
            for case in dataset.cases
        ],
    )


async def evaluate_live_verifier(
    dataset: ClaimVerificationEvalDataset,
    verifier: ClaimVerificationModel,
    *,
    model: str,
    max_concurrency: int = 3,
) -> ClaimVerificationEvalReport:
    """Evaluate one bounded model call for each reviewed fixture."""
    semaphore = asyncio.Semaphore(max_concurrency)

    async def evaluate_case(
        case: ClaimVerificationEvalCase,
    ) -> ClaimVerificationEvalResult:
        async with semaphore:
            inquiry = Inquiry(question=case.inquiry)
            report = ResearchReport(
                inquiry_id=inquiry.id,
                title="Claim verification fixture",
                summary="A single reviewed claim/evidence pair.",
                claims=[case.claim],
                evidence=[case.evidence],
            )
            try:
                verifications = await verifier.verify_claims(
                    inquiry,
                    report,
                    model=model,
                )
            except ResearchFailure as exc:
                return ClaimVerificationEvalResult(
                    case_id=case.id,
                    passed=False,
                    failures=[f"execution_{exc.code.value}"],
                )
            verification = next(
                (
                    item
                    for item in verifications
                    if item.claim_id == case.claim.id
                    and item.evidence_id == case.evidence.id
                ),
                None,
            )
            return (
                score_claim_verification(case, verification)
                if verification is not None
                else ClaimVerificationEvalResult(
                    case_id=case.id,
                    passed=False,
                    failures=["missing_verification"],
                )
            )

    results = await asyncio.gather(
        *(evaluate_case(case) for case in dataset.cases)
    )
    return ClaimVerificationEvalReport(
        dataset_version=dataset.version,
        system=f"live:{model}",
        results=results,
    )


class EvalModelClient(StructuredModelClient, Protocol):
    """A model client that also reports its token use."""

    def drain_usage(self, usage_key: str) -> ModelUsage:
        """Return and clear the usage recorded for one key."""


class _RecordingClient:
    """Keep the counters and enums of one check, never its text."""

    def __init__(self, client: StructuredModelClient) -> None:
        self._client = client
        self.calls = 0
        self.gap: str | None = None
        self.raw_verdict: ClaimVerificationVerdict | None = None

    async def complete(
        self, output_type: type[StructuredOutput], **options: Any
    ) -> StructuredOutput:
        self.calls += 1
        draft = await self._client.complete(output_type, **options)
        if isinstance(draft, VerdictDraft):
            self.gap, self.raw_verdict = draft.gap.value, draft.verdict
        return draft


class VariantObservation(BaseModel):
    """One check without claim, evidence, quote or provider text."""

    case_id: str
    trial: int
    variant: str
    expected: ClaimVerificationVerdict
    observed: ClaimVerificationVerdict | None = None
    model_verdict: ClaimVerificationVerdict | None = None
    gap: str | None = None
    expected_passage: bool = False
    failure_code: str | None = None
    calls: int = 0
    seconds: float = 0
    usage: ModelUsage = Field(default_factory=ModelUsage)

    @property
    def correct(self) -> bool:
        """Require the reviewed verdict, whatever its limitations say."""
        return self.observed is self.expected


class VariantComparison(BaseModel):
    """Paired observations with everything needed to repeat the run."""

    dataset_version: str
    dataset_sha256: str
    prompt_version: str
    prompt_sha256: str
    model_alias: str
    model_revision: str
    settings: dict[str, list[dict[str, Any]]]
    trials: int
    complete: bool
    observations: list[VariantObservation]
    summary: dict[str, dict[str, Any]] = Field(default_factory=dict)
    paired: dict[str, int] = Field(default_factory=dict)


def summarize_variants(
    observations: Sequence[VariantObservation], variants: Sequence[str]
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Count verdicts per variant, then compare the first two on the same checks."""
    supports = ClaimVerificationVerdict.SUPPORTS
    summary: dict[str, dict[str, Any]] = {}
    for name in variants:
        rows = [row for row in observations if row.variant == name]
        usage = ModelUsage()
        for row in rows:
            usage = usage.add(row.usage)
        summary[name] = {
            "observations": len(rows),
            "with_verdict": sum(row.observed is not None for row in rows),
            "correct": sum(row.correct for row in rows),
            "correct_with_expected_passage": sum(
                row.correct and row.expected_passage for row in rows
            ),
            # The most harmful error publishes an unproven claim as confirmed.
            "false_supports": sum(
                row.observed is supports and row.expected is not supports for row in rows
            ),
            "missed_supports": sum(
                row.expected is supports and row.observed is not supports for row in rows
            ),
            "failures": dict(Counter(row.failure_code for row in rows if row.failure_code)),
            "calls": sum(row.calls for row in rows),
            "output_tokens": usage.output_tokens,
            "cost_usd": usage.cost_usd,
            "median_seconds": round(median(row.seconds for row in rows), 2) if rows else None,
        }
    if len(variants) < 2:
        return summary, {}
    first, second = variants[:2]
    results: dict[tuple[str, int], dict[str, bool]] = {}
    for row in observations:
        results.setdefault((row.case_id, row.trial), {})[row.variant] = row.correct
    pairs = Counter(
        (found[first], found[second])
        for found in results.values()
        if first in found and second in found
    )
    return summary, {
        "both_correct": pairs[True, True],
        f"only_{first}": pairs[True, False],
        f"only_{second}": pairs[False, True],
        "neither": pairs[False, False],
    }


async def compare_variants(
    dataset: ClaimVerificationEvalDataset,
    client: EvalModelClient,
    *,
    model: str,
    revision: str,
    dataset_sha256: str,
    variants: Mapping[str, Sequence[Attempt]],
    trials: int = 3,
    max_concurrency: int = 3,
    timeout_seconds: float = 45.0,
) -> VariantComparison:
    """Run every variant on the same pairs and alternate which one goes first."""
    slots = asyncio.Semaphore(max_concurrency)
    names = list(variants)
    observations: list[VariantObservation] = []
    stopped = False

    async def check(case: ClaimVerificationEvalCase, trial: int, name: str) -> None:
        nonlocal stopped
        inquiry = Inquiry(question=case.inquiry)
        report = ResearchReport(
            inquiry_id=inquiry.id,
            title="Claim verification fixture",
            summary="A single reviewed claim/evidence pair.",
            claims=[case.claim],
            evidence=[case.evidence],
        )
        recorder = _RecordingClient(client)
        agent = ClaimVerificationAgent(
            recorder, timeout_seconds=timeout_seconds, attempts=variants[name]
        )
        row = VariantObservation(
            case_id=case.id,
            trial=trial,
            variant=name,
            expected=case.expectation.verdict,
        )
        started = time.perf_counter()
        try:
            for found in await agent.verify_claims(inquiry, report, model=model):
                score = score_claim_verification(case, found)
                row.observed = score.observed_verdict
                row.expected_passage = "missing_expected_quote" not in score.failures
        except ResearchFailure as exc:
            row.failure_code = exc.code.value
            # Do not spend further calls once the account itself is refused.
            stopped = stopped or refuses_all_calls(exc)
        row.seconds = round(time.perf_counter() - started, 3)
        row.calls = recorder.calls
        row.gap, row.model_verdict = recorder.gap, recorder.raw_verdict
        row.usage = client.drain_usage(inquiry.id)
        observations.append(row)

    async def run_case(place: int, case: ClaimVerificationEvalCase, trial: int) -> None:
        async with slots:
            shift = (place + trial) % len(names)
            for name in names[shift:] + names[:shift]:
                if stopped:
                    return
                await check(case, trial, name)

    for trial in range(1, trials + 1):
        await asyncio.gather(
            *(run_case(place, case, trial) for place, case in enumerate(dataset.cases))
        )
    places = {case.id: place for place, case in enumerate(dataset.cases)}
    observations.sort(
        key=lambda row: (row.trial, places[row.case_id], names.index(row.variant))
    )
    summary, paired = summarize_variants(observations, names)
    return VariantComparison(
        dataset_version=dataset.version,
        dataset_sha256=dataset_sha256,
        prompt_version=PROMPT_VERSION,
        prompt_sha256=hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        model_alias=model,
        model_revision=revision,
        settings=describe_variants(variants),
        trials=trials,
        complete=len(observations) == trials * len(dataset.cases) * len(names),
        observations=observations,
        summary=summary,
        paired=paired,
    )


def describe_variants(
    variants: Mapping[str, Sequence[Attempt]],
) -> dict[str, list[dict[str, Any]]]:
    """List the exact settings of each variant in call order."""
    return {
        name: [
            {"max_tokens": attempt.max_tokens, "reasoning": dict(attempt.reasoning)}
            for attempt in attempts
        ]
        for name, attempts in variants.items()
    }


def configured_client() -> OpenRouterClient:
    """Build the shared client from the same settings as a research run."""
    settings = AbundanceSettings.from_environment()
    return OpenRouterClient(
        os.environ.get("OPENROUTER_API_KEY", ""),
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.provider_timeout_seconds,
        max_retries=settings.provider_max_retries,
    )


async def _compare(args: argparse.Namespace, dataset: ClaimVerificationEvalDataset) -> int:
    variants = {name: VARIANTS[name] for name in dict.fromkeys(args.variants)}
    revision = ModelCatalog.resolve(args.compare)
    if args.dry_run:
        plan = {
            "dataset_version": dataset.version,
            "cases": len(dataset.cases),
            "model_revision": revision,
            "trials": args.runs,
            "settings": describe_variants(variants),
            "maximum_model_calls": (
                args.runs * len(dataset.cases) * sum(map(len, variants.values()))
            ),
        }
        json.dump(plan, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    result = await compare_variants(
        dataset,
        configured_client(),
        model=args.compare,
        revision=revision,
        dataset_sha256=hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
        variants=variants,
        trials=args.runs,
        max_concurrency=args.max_concurrency,
    )
    output = args.output or Path("evals/results/claim-verification-variants.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    json.dump({"summary": result.summary, "paired": result.paired}, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if result.complete else 1


def decide_promotion(
    baseline: ClaimVerificationEvalReport,
    candidate: ClaimVerificationEvalSuite,
    *,
    required_mean_pass_rate: float = 0.80,
    required_minimum_pass_rate: float = 0.70,
    required_trial_count: int = 3,
) -> ClaimVerificationPromotionDecision:
    """Require repeatable material improvement before rollout."""
    failures: list[str] = []
    if baseline.dataset_version != candidate.dataset_version:
        failures.append("dataset_version_mismatch")
    if candidate.mean_pass_rate <= baseline.pass_rate:
        failures.append("no_measured_improvement")
    if candidate.mean_pass_rate < required_mean_pass_rate:
        failures.append("mean_pass_rate_below_gate")
    if candidate.minimum_pass_rate < required_minimum_pass_rate:
        failures.append("minimum_pass_rate_below_gate")
    if len(candidate.trials) < required_trial_count:
        failures.append("insufficient_trial_count")
    return ClaimVerificationPromotionDecision(
        passed=not failures,
        baseline_pass_rate=baseline.pass_rate,
        candidate_mean_pass_rate=candidate.mean_pass_rate,
        candidate_minimum_pass_rate=candidate.minimum_pass_rate,
        trial_count=len(candidate.trials),
        required_trial_count=required_trial_count,
        required_mean_pass_rate=required_mean_pass_rate,
        required_minimum_pass_rate=required_minimum_pass_rate,
        failure_codes=failures,
    )


def build_parser() -> argparse.ArgumentParser:
    """Create the component-evaluation CLI contract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evals/claim-verification-cases.json"),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate-only", action="store_true")
    mode.add_argument("--legacy-baseline", action="store_true")
    mode.add_argument("--model", help="Retired with verifier v4. See verification_gate.")
    mode.add_argument(
        "--compare",
        metavar="MODEL",
        help="Compare reasoning settings on the same pairs without a promotion gate.",
    )
    mode.add_argument(
        "--summarize",
        type=Path,
        metavar="CANDIDATE",
        help="Read saved trials and the baseline offline, writing JSON to stdout.",
    )
    parser.add_argument(
        "--variants",
        nargs="+",
        choices=VARIANTS,
        default=["without-reasoning", "with-reasoning"],
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the settings and the call limit of --compare without any request.",
    )
    parser.add_argument("--runs", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--max-concurrency", type=int, default=3, choices=range(1, 9))
    parser.add_argument(
        "--baseline",
        type=Path,
        default=Path("evals/baselines/claim-verification-legacy.json"),
    )
    parser.add_argument("--output", type=Path)
    return parser


async def _main() -> int:
    args = build_parser().parse_args()
    dataset = load_claim_verification_dataset(args.dataset)
    if args.dry_run and not args.compare:
        raise SystemExit("--dry-run requires --compare")
    if args.validate_only:
        return 0
    if args.compare:
        return await _compare(args, dataset)
    if args.model is not None:
        # This gate requires free-text limitations, which v5 no longer returns.
        raise SystemExit(
            "--model measured verifiers up to v4. "
            "Use python -m abundance_research.verification_gate for v5."
        )
    if args.summarize:
        if args.output:
            raise SystemExit("--summarize writes only to stdout")
        baseline = ClaimVerificationEvalReport.model_validate_json(
            args.baseline.read_text(encoding="utf-8")
        )
        candidate = ClaimVerificationCandidateArtifact.model_validate_json(
            args.summarize.read_text(encoding="utf-8")
        )
        json.dump(candidate.summarize(dataset, baseline), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    output = args.output or Path("evals/baselines/claim-verification-legacy.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        evaluate_legacy_baseline(dataset).model_dump_json(indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
