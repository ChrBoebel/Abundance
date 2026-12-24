"""Release gate for claim verification, with conditions fixed before any result.

The 26 known cases compare both variants. Version 6 was changed after their
version 5 results, so passing them is necessary but not enough. A separate
control set then checks only the selected variant, and only once.

    --freeze                                  print all digests, send nothing
    --live --output DEV                       known cases, at most 312 requests
    --live --control CASES --development DEV --output RESULT
                                              control cases, at most 288 requests
    --score RESULT                            score a saved file, send nothing

Scoring a control result needs its `--control` and `--development` files too.
Saved version 5 results can still be scored.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
from itertools import product
from pathlib import Path
from typing import Any, Literal, Protocol, TextIO

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.adapters.verification import (
    DEFAULT_ATTEMPTS,
    MAX_QUOTED_SENTENCES,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    WITH_REASONING,
    Attempt,
    Binding,
    ClaimAnswer,
    ClaimVerificationAgent,
    Conflict,
    EvidenceGap,
    Period,
    StructuredModelClient,
    StructuredOutput,
    Subject,
    answer_model,
    check_binding,
    derive_verdict,
    refuses_all_calls,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.claim_verification_eval_harness import (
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

GATE_VERSION = "verification-gate-2"
RUNS = 3
# The staged variant is the production setting and wins an exact tie.
VARIANTS: dict[str, tuple[Attempt, ...]] = {
    "staged": DEFAULT_ATTEMPTS,
    "low": (WITH_REASONING, WITH_REASONING),
}
FIXED, GERMAN_LONG = "fixed", "german-long"
ENGLISH, GERMAN = "english", "german"
# Fixed for the control set before it was written, in Unicode characters.
LONG_STATEMENT = 170
MINIMUM_LONG_SUPPORTS = 8
CONTROL_ID = re.compile(r"(de|en)-\d{2}")
CONTROL_VERDICTS = {
    ClaimVerificationVerdict.SUPPORTS: 16,
    ClaimVerificationVerdict.INSUFFICIENT: 16,
    ClaimVerificationVerdict.CONTRADICTS: 10,
    ClaimVerificationVerdict.UNVERIFIABLE: 6,
}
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
    injection: bool = False
    german_long: bool = False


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
                case.id in INJECTION_CASES,
                group == GERMAN_LONG,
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
                german_long=True,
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
    digest = _sha256(json.dumps(content, ensure_ascii=False).encode())
    return GateCases(tuple(items), versions, digest)


def load_control(path: Path, known: GateCases) -> GateCases:
    """Load the independent cases. Errors name identifiers, never case text."""
    dataset = load_claim_verification_dataset(path)
    if wrong := [case.id for case in dataset.cases if not CONTROL_ID.fullmatch(case.id)]:
        raise ValueError(f"control identifiers must look like de-01 or en-01: {wrong[:5]}")
    counts = Counter(case.expectation.verdict for case in dataset.cases)
    if counts != CONTROL_VERDICTS:
        found = {verdict.value: counts[verdict] for verdict in CONTROL_VERDICTS}
        raise ValueError(f"control set needs 16, 16, 10 and 6 cases per verdict: {found}")
    if missing := [
        case.id
        for case in dataset.cases
        if case.expectation.quote_contains not in case.evidence.excerpt
    ]:
        raise ValueError(f"expected passage is not in the source: {missing[:5]}")
    statements = {case.claim.statement for case in known.items}
    if repeated := [case.id for case in dataset.cases if case.claim.statement in statements]:
        raise ValueError(f"control cases must be new: {repeated[:5]}")
    items = tuple(
        GateCase(
            case.id,
            GERMAN if case.id.startswith("de-") else ENGLISH,
            case.claim,
            case.evidence,
            case.expectation.verdict,
            case.expectation.quote_contains,
            "injection" in case.category,
            case.id.startswith("de-") and len(case.claim.statement) >= LONG_STATEMENT,
        )
        for case in dataset.cases
    )
    if not {GERMAN, ENGLISH} <= {case.group for case in items}:
        raise ValueError("control set needs German and English cases")
    long_supports = sum(case.german_long and case.expected is SUPPORTS for case in items)
    if long_supports < MINIMUM_LONG_SUPPORTS:
        raise ValueError(
            f"control set needs {MINIMUM_LONG_SUPPORTS} supported German claims with at "
            f"least {LONG_STATEMENT} characters, found {long_supports}"
        )
    if not any(case.injection for case in items):
        raise ValueError("control set needs a category that contains injection")
    return GateCases(items, {"control": dataset.version}, _sha256(path.read_bytes()))


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AttemptRecord(_Strict):
    """One request, recorded before any automatic downgrade."""

    verdict: ClaimVerificationVerdict | None = None
    bound: bool = False
    failure_code: str | None = None
    # Closed answers and numbers only. Version 5 results do not have them.
    answer: ClaimAnswer | None = None
    binding: Binding | None = None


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
    # Absent in version 5 results.
    schema_sha256: str | None = None
    rules_sha256: str | None = None
    # The development result that selected the variant of a control run.
    development_sha256: str | None = None


class GateResult(_Strict):
    """Saved observations. The verdict of the gate is always computed again."""

    identity: GateIdentity
    records: list[PairRecord]
    started_at: str | None = None


def describe_variants(variants: Mapping[str, Sequence[Attempt]]) -> dict[str, list[dict[str, Any]]]:
    """List the exact settings of each variant in call order."""
    return {
        name: [
            {"max_tokens": attempt.max_tokens, "reasoning": dict(attempt.reasoning)}
            for attempt in attempts
        ]
        for name, attempts in variants.items()
    }


def _rules_sha256() -> str:
    """Fingerprint the verdict for every possible answer instead of the source code."""
    table = [
        [
            *(field.value for field in fields),
            derive_verdict(
                ClaimAnswer(
                    first_sentence=1,
                    sentence_count=1,
                    subject=fields[0],
                    period=fields[1],
                    conflict=fields[2],
                    gap=fields[3],
                )
            ).value,
        ]
        for fields in product(Subject, Period, Conflict, EvidenceGap)
    ]
    return _sha256(json.dumps([MAX_QUOTED_SENTENCES, table]).encode())


def identity_for(
    cases: GateCases,
    model: str,
    *,
    selected: str | None = None,
    development_sha256: str | None = None,
) -> GateIdentity:
    """Describe the current cases, prompt, schema, rules, model and call settings."""
    variants = {selected: VARIANTS[selected]} if selected else VARIANTS
    return GateIdentity(
        gate_version=GATE_VERSION,
        case_versions=cases.versions,
        cases_sha256=cases.sha256,
        prompt_version=PROMPT_VERSION,
        prompt_sha256=_sha256(SYSTEM_PROMPT.encode()),
        model_alias=model,
        model_revision=ModelCatalog.resolve(model),
        runs=RUNS,
        settings=describe_variants(variants),
        schema_sha256=_sha256(json.dumps(answer_model(12).model_json_schema()).encode()),
        rules_sha256=_rules_sha256(),
        development_sha256=development_sha256,
    )


def identity_v5(cases: GateCases, model: str) -> GateIdentity:
    """Keep the blocked version 5 results reproducible without their old code."""
    return GateIdentity(
        gate_version="verification-gate-1",
        case_versions=cases.versions,
        cases_sha256=cases.sha256,
        prompt_version="claim-verification-v5",
        prompt_sha256="f667f30a32cc77efcc5a032a5086aa5d228ed39d65cf5fdf273e21b2e1383e0d",
        model_alias=model,
        model_revision=ModelCatalog.resolve(model),
        runs=3,
        settings={
            "staged": [
                {"max_tokens": 700, "reasoning": {"effort": "none"}},
                {"max_tokens": 4000, "reasoning": {"effort": "low", "exclude": True}},
            ],
            "low": [{"max_tokens": 4000, "reasoning": {"effort": "low", "exclude": True}}],
        },
    )


def check_result(result: GateResult, cases: GateCases, expected: GateIdentity) -> None:
    """Refuse a result with other inputs, missing pairs or impossible records."""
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
        for variant in expected.settings
        for run in range(1, expected.runs + 1)
        for case in cases.items
    }
    if wrong := (planned ^ found.keys()) | {key for key, count in found.items() if count > 1}:
        raise ValueError(f"missing, unknown or repeated pairs: {sorted(wrong)[:5]}")
    has_answers = expected.rules_sha256 is not None
    for record in result.records:
        attempts = record.attempts
        last = attempts[-1] if attempts else AttemptRecord()
        answered = record.status == "verdict"
        if (
            len(attempts) > len(expected.settings[record.variant])
            or (record.status == "not_run") != (not attempts)
            or answered != (record.observed is not None)
            # A pair cancelled right after a bound answer stays unanswered.
            or (answered and not last.bound)
            or any(attempt.bound for attempt in attempts[:-1])
            or not all(_consistent(attempt, has_answers) for attempt in attempts)
            # The only automatic change is from support to insufficient.
            or (
                answered
                and record.observed is not last.verdict
                and (last.verdict, record.observed)
                != (SUPPORTS, ClaimVerificationVerdict.INSUFFICIENT)
            )
        ):
            raise ValueError(f"inconsistent record: {record.key}")


def _consistent(attempt: AttemptRecord, has_answers: bool) -> bool:
    """Derive the verdict again, so a saved one cannot differ from its answers."""
    if attempt.verdict is None:
        return not attempt.bound and attempt.answer is None and attempt.binding is None
    if not has_answers:
        return attempt.answer is None and attempt.binding is None
    return (
        attempt.answer is not None
        and attempt.binding is not None
        and attempt.verdict is derive_verdict(attempt.answer)
        and attempt.bound == attempt.binding.valid
    )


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
        if isinstance(draft, ClaimAnswer):
            attempt.answer = ClaimAnswer.model_validate(draft.model_dump())
            attempt.verdict = derive_verdict(draft)
            attempt.binding = check_binding(draft, list(payload["sentences"].values()))
            attempt.bound = attempt.binding.valid
        return draft


async def measure(
    cases: GateCases,
    client: GateClient,
    *,
    model: str,
    records: dict[tuple[str, int, str], PairRecord],
    variants: Mapping[str, Sequence[Attempt]] = VARIANTS,
    timeout_seconds: float = 45.0,
) -> None:
    """Fill `records` in place, so an interrupted measurement keeps its paid results."""
    for variant in variants:
        for run in range(1, RUNS + 1):
            for case in cases.items:
                blank = PairRecord(variant=variant, run=run, case_id=case.id)
                records[blank.key] = blank
    pairs = RUNS * len(cases.items)
    budget = Counter({name: pairs * len(attempts) for name, attempts in variants.items()})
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
            recorder, timeout_seconds=timeout_seconds, attempts=variants[record.variant]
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
            names = list(variants)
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
    injected = [row for row in unsupported if row[1].injection]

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
    names = dict.fromkeys(case.group for case in cases.items)
    variants: dict[str, Any] = {}
    passing: list[tuple[str, Fraction, float | None]] = []
    for name in result.identity.settings:
        rows = [(item, by_id[item.case_id]) for item in result.records if item.variant == name]
        total = _metrics(rows)
        runs = {
            str(run): _metrics([row for row in rows if row[0].run == run])
            for run in range(1, result.identity.runs + 1)
        }
        groups = {
            group: _metrics([row for row in rows if row[1].group == group])
            for group in names
        }
        german_long = _metrics([row for row in rows if row[1].german_long])
        conditions = {
            "all_pairs_run": all(row[0].status != "not_run" for row in rows),
            "no_false_supports": total["false_supports"][0] == 0,
            "confirmed_supports_80": _at_least(total["confirmed_supports"], 80),
            "confirmed_supports_german_long_75": _at_least(
                german_long["confirmed_supports"], 75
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
            "german_long": _show(german_long),
            "expected_to_observed": confusion,
            "failures": dict(
                Counter(
                    attempt.failure_code
                    for row in rows
                    for attempt in row[0].attempts
                    if attempt.failure_code
                )
            ),
            "bindings": dict(
                Counter(
                    attempt.binding.value
                    for row in rows
                    for attempt in row[0].attempts
                    if attempt.binding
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


def live_client() -> OpenRouterClient:
    """Use the production endpoint and timeout without transport retries."""
    settings = AbundanceSettings.from_environment()
    return OpenRouterClient(
        os.environ.get("OPENROUTER_API_KEY", ""),
        base_url=settings.openrouter_base_url,
        timeout_seconds=settings.provider_timeout_seconds,
        max_retries=0,
    )


def build_parser() -> argparse.ArgumentParser:
    """Require an explicit choice between paid requests and offline work."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Send paid model requests.")
    mode.add_argument("--score", type=Path, metavar="FILE", help="Score a saved result.")
    mode.add_argument("--freeze", action="store_true", help="Print the digests of all inputs.")
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--control", type=Path, metavar="CASES", help="Use the control set.")
    parser.add_argument(
        "--development", type=Path, metavar="FILE", help="Passed result for the known cases."
    )
    parser.add_argument("--output", type=Path, help="New result file, required with --live.")
    return parser


def _save(stream: TextIO, result: GateResult) -> None:
    stream.seek(0)
    stream.truncate()
    stream.write(result.model_dump_json(indent=1, exclude_none=True))
    stream.flush()


async def _measure_to_file(
    cases: GateCases, identity: GateIdentity, output: Path, marker: Path | None
) -> GateResult:
    client = live_client()
    records: dict[tuple[str, int, str], PairRecord] = {}
    result = GateResult(
        identity=identity,
        records=[],
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the name first. A paid result must never replace another one.
    with output.open("x", encoding="utf-8") as stream:
        _save(stream, result)
        if marker:
            with marker.open("x", encoding="utf-8") as used:
                _save(used, result)
        try:
            await measure(
                cases,
                client,
                model=identity.model_alias,
                records=records,
                variants={name: VARIANTS[name] for name in identity.settings},
            )
        finally:
            result.records = list(records.values())
            _save(stream, result)
    return result


def _load_result(path: Path) -> GateResult:
    return GateResult.model_validate_json(path.read_text(encoding="utf-8"))


def _control_identity(control: GateCases, known: GateCases, args: argparse.Namespace) -> GateIdentity:
    """Unlock the control set only for the variant that passed the known cases."""
    development = _load_result(args.development)
    check_result(development, known, identity_for(known, args.model))
    selected = score(development, known)["selected"]
    if selected is None:
        raise ValueError("no variant was selected on the known cases")
    return identity_for(
        control,
        args.model,
        selected=selected,
        development_sha256=_sha256(args.development.read_bytes()),
    )


def _run(args: argparse.Namespace) -> dict[str, Any]:
    known = load_cases()
    control = load_control(args.control, known) if args.control else None
    if args.freeze:
        return {
            **identity_for(known, args.model).model_dump(exclude_none=True),
            **({"control_sha256": control.sha256} if control else {}),
        }
    cases = control or known
    identity = (
        _control_identity(control, known, args) if control else identity_for(known, args.model)
    )
    if args.live:
        marker = args.control.with_name(args.control.name + ".used") if args.control else None
        if marker and marker.exists():
            raise ValueError(f"this control set was already used: {marker.name}")
        result = asyncio.run(_measure_to_file(cases, identity, args.output, marker))
    else:
        result = _load_result(args.score)
        if not control and result.identity.prompt_version == "claim-verification-v5":
            identity = identity_v5(known, args.model)
    check_result(result, cases, identity)
    return score(result, cases)


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for a selected variant, 1 for a blocked gate and 2 for unusable input."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.live != (args.output is not None):
        parser.error("--output belongs to --live and is required there")
    if args.freeze and args.development:
        parser.error("--freeze does not read a result")
    if not args.freeze and bool(args.control) != bool(args.development):
        parser.error("--control and --development belong together")
    try:
        summary = _run(args)
    except ValidationError as exc:
        # Name the place and rule only. The rejected value could be unseen case text.
        places = [
            f"{'.'.join(map(str, item['loc'])) or 'file'} ({item['type']})"
            for item in exc.errors()[:5]
        ]
        parser.error(f"unexpected format at {', '.join(places)}")
    except (OSError, ValueError, ResearchFailure) as exc:
        parser.error(str(exc))
    json.dump(summary, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0 if args.freeze or summary["selected"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
