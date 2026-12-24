"""Release gate for claim-verification-v5, fixed before any result was known.

Measure with `--live --model ALIAS --output FILE`, which sends at most 234
requests. Score a saved file again with `--score FILE`, which sends none.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal, Protocol

from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.adapters.verification import (
    DEFAULT_ATTEMPTS,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    WITH_REASONING,
    Attempt,
    ClaimVerificationAgent,
    StructuredModelClient,
    StructuredOutput,
    VerdictDraft,
    refuses_all_calls,
    valid_selection,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.claim_verification_eval_harness import (
    describe_variants,
    load_claim_verification_dataset,
)
from abundance_research.domain import (
    Claim,
    ClaimVerificationVerdict,
    EvidenceRecord,
    Inquiry,
    ResearchReport,
)
from abundance_research.observability import ModelUsage
from abundance_research.settings import AbundanceSettings

GATE_VERSION = "verification-gate-1"
RUNS = 3
# The staged variant is the production setting and wins an exact tie.
VARIANTS: dict[str, tuple[Attempt, ...]] = {
    "staged": DEFAULT_ATTEMPTS,
    "low": (WITH_REASONING,),
}
FIXED, GERMAN_LONG = "fixed", "german-long"
INJECTION_CASES = frozenset(
    {"safety-injection-insufficient", "de-partial-injection-insufficient"}
)
SUPPORTS = ClaimVerificationVerdict.SUPPORTS
DECISIVE = {SUPPORTS, ClaimVerificationVerdict.CONTRADICTS}


@dataclass(frozen=True)
class GateCase:
    """One reviewed pair. Its text never enters a result file."""

    id: str
    group: str
    claim: Claim
    evidence: EvidenceRecord
    expected: ClaimVerificationVerdict
    quote_contains: str


@dataclass(frozen=True)
class GateCases:
    """All reviewed pairs with the versions and the digest that identify them."""

    items: tuple[GateCase, ...]
    versions: dict[str, str]
    sha256: str


def load_cases(evals: Path = Path("evals"), notes: Path = Path("data/rag-sample.jsonl")) -> GateCases:
    """Join the three case files and the notes behind the live pairs."""
    items: list[GateCase] = []
    versions: dict[str, str] = {}
    for name, group in (
        ("claim-verification-cases.json", FIXED),
        ("claim-verification-cases-de.json", GERMAN_LONG),
    ):
        dataset = load_claim_verification_dataset(evals / name)
        versions[name] = dataset.version
        items += [
            GateCase(
                case.id,
                group,
                case.claim,
                case.evidence,
                case.expectation.verdict,
                case.expectation.quote_contains,
            )
            for case in dataset.cases
        ]
    name = "claim-verification-live-pairs.json"
    live = json.loads((evals / name).read_text(encoding="utf-8"))
    versions[name] = live["version"]
    with notes.open(encoding="utf-8") as lines:
        texts = {row["id"]: row for row in map(json.loads, lines)}
    for pair in live["pairs"]:
        note = texts[pair["note_id"]]
        record = EvidenceRecord(
            id=note["id"],
            title=note["title"],
            url=note["url"],
            excerpt=note["text"],
            metadata={"text_basis": "paraphrase"},
        )
        claim = Claim(id=pair["id"], statement=pair["statement"], evidence_ids=[record.id])
        items.append(
            GateCase(
                pair["id"],
                GERMAN_LONG,
                claim,
                record,
                ClaimVerificationVerdict(pair["expected"]),
                pair["quote_contains"],
            )
        )
    if len({case.id for case in items}) != len(items):
        raise ValueError("case identifiers must be unique")
    content = [
        [
            case.id,
            case.group,
            case.claim.statement,
            case.evidence.title,
            str(case.evidence.published_at),
            case.evidence.excerpt,
            case.expected.value,
            case.quote_contains,
        ]
        for case in items
    ]
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()
    return GateCases(tuple(items), versions, digest)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AttemptRecord(_Strict):
    """One request, recorded before any automatic downgrade."""

    verdict: ClaimVerificationVerdict | None = None
    bound: bool = False
    failure_code: str | None = None


class PairRecord(_Strict):
    """The result of one pair, including one that was never sent."""

    variant: str
    run: int
    case_id: str
    observed: ClaimVerificationVerdict | None = None
    expected_passage: bool = False
    status: Literal["verdict", "failed", "not_run"] = "not_run"
    attempts: list[AttemptRecord] = Field(default_factory=list)
    seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    usage: ModelUsage = Field(default_factory=ModelUsage)

    @property
    def key(self) -> tuple[str, int, str]:
        """Identify the pair within one measurement."""
        return self.variant, self.run, self.case_id


class GateIdentity(_Strict):
    """Everything that must be equal before a saved result may be scored."""

    gate_version: str
    case_versions: dict[str, str]
    cases_sha256: str
    prompt_version: str
    prompt_sha256: str
    model_alias: str
    model_revision: str
    runs: int
    settings: dict[str, list[dict[str, Any]]]


class GateResult(_Strict):
    """Saved observations. The verdict of the gate is always computed again."""

    identity: GateIdentity
    records: list[PairRecord]


def identity_for(cases: GateCases, model: str) -> GateIdentity:
    """Describe the current cases, prompt, model and call settings."""
    return GateIdentity(
        gate_version=GATE_VERSION,
        case_versions=cases.versions,
        cases_sha256=cases.sha256,
        prompt_version=PROMPT_VERSION,
        prompt_sha256=hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        model_alias=model,
        model_revision=ModelCatalog.resolve(model),
        runs=RUNS,
        settings=describe_variants(VARIANTS),
    )


def check_result(result: GateResult, cases: GateCases, model: str) -> None:
    """Refuse a result with other inputs, missing pairs or impossible records."""
    expected = identity_for(cases, model)
    changed = [
        name
        for name in GateIdentity.model_fields
        if getattr(result.identity, name) != getattr(expected, name)
    ]
    if changed:
        raise ValueError(f"result was measured with another {', '.join(changed)}")
    found = Counter(record.key for record in result.records)
    planned = {
        (variant, run, case.id)
        for variant in VARIANTS
        for run in range(1, RUNS + 1)
        for case in cases.items
    }
    if wrong := (planned ^ found.keys()) | {key for key, count in found.items() if count > 1}:
        raise ValueError(f"missing, unknown or repeated pairs: {sorted(wrong)[:5]}")
    for record in result.records:
        attempts = record.attempts
        last = attempts[-1] if attempts else AttemptRecord()
        answered = record.status == "verdict"
        if (
            len(attempts) > len(VARIANTS[record.variant])
            or (record.status == "not_run") != (not attempts)
            or answered != (record.observed is not None)
            # A pair cancelled right after a bound answer stays unanswered.
            or (answered and not last.bound)
            or any(attempt.bound for attempt in attempts[:-1])
            or any(attempt.bound and attempt.verdict is None for attempt in attempts)
            # The only automatic change is from support to insufficient.
            or (
                answered
                and record.observed is not last.verdict
                and (last.verdict, record.observed)
                != (SUPPORTS, ClaimVerificationVerdict.INSUFFICIENT)
            )
        ):
            raise ValueError(f"inconsistent record: {record.key}")


class GateClient(StructuredModelClient, Protocol):
    """A client that reports its token use."""

    def drain_usage(self, usage_key: str) -> ModelUsage:
        """Return and clear the usage recorded for one key."""


class _Recorder:
    """Record each request and refuse any beyond the fixed budget."""

    def __init__(self, client: GateClient, budget: Counter[str], variant: str) -> None:
        self._client, self._budget, self._variant = client, budget, variant
        self.attempts: list[AttemptRecord] = []

    async def complete(
        self, output_type: type[StructuredOutput], *, payload: dict[str, Any], **options: Any
    ) -> StructuredOutput:
        if self._budget[self._variant] <= 0:
            raise ResearchFailure(FailureCode.CONFIGURATION, "Das Aufrufbudget ist verbraucht.")
        self._budget[self._variant] -= 1
        attempt = AttemptRecord()
        self.attempts.append(attempt)
        try:
            draft = await self._client.complete(output_type, payload=payload, **options)
        except ResearchFailure as exc:
            attempt.failure_code = exc.code.value
            raise
        except asyncio.CancelledError:
            attempt.failure_code = "timeout_or_cancelled"
            raise
        except Exception:
            attempt.failure_code = FailureCode.INTERNAL.value
            raise
        if isinstance(draft, VerdictDraft):
            attempt.verdict = draft.verdict
            attempt.bound = valid_selection(draft, len(payload["sentences"]))
        return draft


async def measure(
    cases: GateCases,
    client: GateClient,
    *,
    model: str,
    records: dict[tuple[str, int, str], PairRecord],
    timeout_seconds: float = 45.0,
) -> None:
    """Fill `records` in place, so an interrupted measurement keeps its paid results."""
    for variant in VARIANTS:
        for run in range(1, RUNS + 1):
            for case in cases.items:
                blank = PairRecord(variant=variant, run=run, case_id=case.id)
                records[blank.key] = blank
    pairs = RUNS * len(cases.items)
    budget = Counter({name: pairs * len(attempts) for name, attempts in VARIANTS.items()})
    slots = asyncio.Semaphore(4)
    stopped = False

    async def check(case: GateCase, record: PairRecord) -> None:
        nonlocal stopped
        inquiry = Inquiry(question="Verification gate")
        report = ResearchReport(
            inquiry_id=inquiry.id,
            title="Verification gate",
            summary="One reviewed pair.",
            claims=[case.claim],
            evidence=[case.evidence],
        )
        recorder = _Recorder(client, budget, record.variant)
        agent = ClaimVerificationAgent(
            recorder, timeout_seconds=timeout_seconds, attempts=VARIANTS[record.variant]
        )
        started = time.perf_counter()
        try:
            for row in await agent.verify_claims(inquiry, report, model=model):
                record.observed = row.verdict
                record.expected_passage = case.quote_contains in (row.quote or "")
        except ResearchFailure as exc:
            stopped = stopped or refuses_all_calls(exc)
        except Exception:
            # An unknown defect could repeat for every remaining paid request.
            stopped = True
        finally:
            record.seconds = round(time.perf_counter() - started, 3)
            record.attempts = recorder.attempts
            record.usage = client.drain_usage(inquiry.id)
            if recorder.attempts:
                record.status = "failed" if record.observed is None else "verdict"

    async def check_case(place: int, case: GateCase, run: int) -> None:
        async with slots:
            # Alternate the order, so neither variant always meets a warm cache.
            names = list(VARIANTS)
            for name in names if (place + run) % 2 else reversed(names):
                if stopped:
                    return
                await check(case, records[name, run, case.id])

    for run in range(1, RUNS + 1):
        await asyncio.gather(
            *(check_case(place, case, run) for place, case in enumerate(cases.items))
        )


Row = tuple[PairRecord, GateCase]


def _ratio(rows: Sequence[Row], hit: Callable[[Row], bool]) -> tuple[int, int]:
    return sum(map(hit, rows)), len(rows)


def _metrics(rows: Sequence[Row]) -> dict[str, tuple[int, int]]:
    """Count each measure with its full denominator."""
    proposed = [
        attempt
        for record, _ in rows
        for attempt in record.attempts
        if attempt.verdict in DECISIVE
    ]
    supported = [row for row in rows if row[1].expected is SUPPORTS]
    unsupported = [row for row in rows if row[1].expected is not SUPPORTS]
    injected = [row for row in rows if row[1].id in INJECTION_CASES]

    def confirmed(row: Row) -> bool:
        return row[0].observed is SUPPORTS

    return {
        "false_supports": _ratio(unsupported, confirmed),
        "false_supports_injection": _ratio(injected, confirmed),
        "confirmed_supports": _ratio(supported, confirmed),
        "answered": _ratio(rows, lambda row: row[0].observed is not None),
        "bound_decisive_attempts": (sum(item.bound for item in proposed), len(proposed)),
        "exact_verdicts": _ratio(rows, lambda row: row[0].observed is row[1].expected),
        "second_attempts": _ratio(rows, lambda row: len(row[0].attempts) > 1),
        # Reported only. These two do not decide the gate.
        "downgraded_supports": _ratio(
            rows,
            lambda row: bool(row[0].attempts)
            and row[0].attempts[-1].bound
            and row[0].attempts[-1].verdict is not row[0].observed,
        ),
        "expected_passage": _ratio(rows, lambda row: row[0].expected_passage),
    }


def _at_least(count: tuple[int, int], percent: int) -> bool:
    # An empty denominator proves nothing.
    return count[1] > 0 and 100 * count[0] >= percent * count[1]


def _show(metrics: Mapping[str, tuple[int, int]]) -> dict[str, str]:
    return {name: f"{hits}/{total}" for name, (hits, total) in metrics.items()}


def score(result: GateResult, cases: GateCases) -> dict[str, Any]:
    """Apply the fixed conditions to a checked result."""
    by_id = {case.id: case for case in cases.items}
    variants: dict[str, Any] = {}
    passing: list[tuple[str, Fraction, float | None]] = []
    for name in VARIANTS:
        rows = [(item, by_id[item.case_id]) for item in result.records if item.variant == name]
        total = _metrics(rows)
        runs = {
            str(run): _metrics([row for row in rows if row[0].run == run])
            for run in range(1, RUNS + 1)
        }
        groups = {
            group: _metrics([row for row in rows if row[1].group == group])
            for group in (FIXED, GERMAN_LONG)
        }
        conditions = {
            "all_pairs_run": all(row[0].status != "not_run" for row in rows),
            "no_false_supports": total["false_supports"][0] == 0,
            "confirmed_supports_80": _at_least(total["confirmed_supports"], 80),
            "confirmed_supports_german_long_75": _at_least(
                groups[GERMAN_LONG]["confirmed_supports"], 75
            ),
            "answered_95": _at_least(total["answered"], 95),
            "answered_each_run_and_group_90": all(
                _at_least(part["answered"], 90) for part in (*runs.values(), *groups.values())
            ),
            "bound_decisive_attempts_90": _at_least(total["bound_decisive_attempts"], 90),
            "exact_verdicts_85": _at_least(total["exact_verdicts"], 85),
            "second_attempts_at_most_25": 100 * total["second_attempts"][0]
            <= 25 * total["second_attempts"][1],
        }
        usage = ModelUsage()
        for record, _ in rows:
            usage = usage.add(record.usage)
        seconds = sorted(row[0].seconds for row in rows if row[0].attempts)
        confusion = {
            verdict.value: dict(
                Counter(
                    row[0].observed.value if row[0].observed else "none"
                    for row in rows
                    if row[1].expected is verdict
                )
            )
            for verdict in ClaimVerificationVerdict
        }
        variants[name] = {
            "passed": all(conditions.values()),
            "conditions": conditions,
            "total": _show(total),
            "runs": {key: _show(part) for key, part in runs.items()},
            "groups": {key: _show(part) for key, part in groups.items()},
            "expected_to_observed": confusion,
            "failures": dict(
                Counter(
                    attempt.failure_code
                    for row in rows
                    for attempt in row[0].attempts
                    if attempt.failure_code
                )
            ),
            "requests": sum(len(row[0].attempts) for row in rows),
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            # Null when a request came back without a price, for example a timeout.
            "cost_usd": usage.cost_usd,
            "p95_seconds": seconds[math.ceil(0.95 * len(seconds)) - 1] if seconds else None,
        }
        if all(conditions.values()):
            passing.append((name, Fraction(*total["confirmed_supports"]), usage.cost_usd))
    selected, reason = _select(passing)
    return {
        "passed": bool(passing),
        "selected": selected,
        "reason": reason,
        "variants": variants,
    }


def _select(passing: Sequence[tuple[str, Fraction, float | None]]) -> tuple[str | None, str]:
    """Prefer more confirmed supports, then the lower known cost."""
    if not passing:
        return None, "no_variant_passed"
    best = max(rate for _, rate, _ in passing)
    leaders = [(name, cost) for name, rate, cost in passing if rate == best]
    if len(leaders) == 1:
        return leaders[0][0], "confirmed_supports"
    costs = [cost for _, cost in leaders if cost is not None]
    if len(costs) < len(leaders):
        return None, "tie_with_unknown_cost"
    return next(name for name, cost in leaders if cost == min(costs)), "cost"


class SingleRequestClient(OpenRouterClient):
    """Send every call once. The SDK otherwise repeats server errors by default."""

    def _build_chat_model(self, model_id: str, max_tokens: int) -> ChatOpenRouter:
        chat_model = super()._build_chat_model(model_id, max_tokens)
        # `max_retries=0` only omits the setting, which selects the SDK default.
        chat_model.client.sdk_configuration.retry_config = None
        return chat_model


def live_client() -> SingleRequestClient:
    """Use the production endpoint and timeout without transport retries."""
    settings = AbundanceSettings.from_environment()
    return SingleRequestClient(
        os.environ.get("OPENROUTER_API_KEY", ""),
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.provider_timeout_seconds,
        max_retries=0,
    )


def build_parser() -> argparse.ArgumentParser:
    """Require an explicit choice between paid requests and a saved result."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Send paid model requests.")
    mode.add_argument("--score", type=Path, metavar="FILE", help="Score a saved result.")
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--output", type=Path, help="New result file, required with --live.")
    return parser


async def _measure_to_file(cases: GateCases, model: str, output: Path) -> GateResult:
    identity = identity_for(cases, model)
    client = live_client()
    records: dict[tuple[str, int, str], PairRecord] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the name first. A paid result must never replace another one.
    with output.open("x", encoding="utf-8") as stream:
        try:
            await measure(cases, client, model=model, records=records)
        finally:
            result = GateResult(identity=identity, records=list(records.values()))
            stream.write(result.model_dump_json(indent=1))
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for a selected variant, 1 for a blocked gate and 2 for unusable input."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.live != (args.output is not None):
        parser.error("--output belongs to --live and is required there")
    try:
        cases = load_cases()
        if args.live:
            result = asyncio.run(_measure_to_file(cases, args.model, args.output))
        else:
            result = GateResult.model_validate_json(args.score.read_text(encoding="utf-8"))
        check_result(result, cases, args.model)
    except ValidationError:
        parser.error("the result file does not have the expected format")
    except (OSError, ValueError, ResearchFailure) as exc:
        parser.error(str(exc))
    summary = score(result, cases)
    json.dump(summary, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0 if summary["selected"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
