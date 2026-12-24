"""Compare three saved runs of one joint configuration against ADR 0005.

Reads results of `evals.live_comparison`, makes no request and prints JSON.
The output holds counts, states and cost. It contains no report text, title,
link, path, query or ID, and it never declares a release.

    python -m evals.joint_series first.json second.json third.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

from abundance_research.application.errors import FailureCode
from abundance_research.domain import (
    Origin,
    ResearchMode,
    TrackStatus,
    VerificationStatus,
)
from evals.live_comparison import (
    CASES,
    acceptance_failures,
    expected_vectors,
    provenance,
    track_failures,
)
from evals.record_run import ASSESSMENT, MODEL_NAMES, USAGE, WEB_USAGE, record

RUNS = 3
MAX_MEDIAN_MS = 150_000
MAX_COST_USD = 0.05
# No saved result can prove these two criteria.
UNPROVEN = ["quotes_compared_with_originals_by_a_person", "canary_text_never_sent"]
_HTTP = re.compile(r"http_[0-9]{3}")
_GRAPH = re.compile(r"research-graph-v[0-9]{1,4}")
# Every code that a saved run can hold. Anything else is published as "unknown".
_CODES = {
    *(code.value for code in FailureCode),
    *"""
    failed incomplete_stream private_quotes_exposed
    insufficient_sources insufficient_claim_evidence_coverage
    insufficient_citation_integrity insufficient_evidence_utilization
    insufficient_counterevidence insufficient_primary_sources
    insufficient_source_diversity insufficient_topic_focus
    broken_evidence_links unsupported_high_confidence_claims
    duration_budget_exceeded duration_unavailable cost_budget_exceeded cost_unavailable
    incomplete_evidence_assessment incomplete_claim_verification
    unchecked_claim_not_marked duplicate_work missing_claim_checks
    too_few_checked_pairs unbound_confirmed_claim too_few_confirmed_claims
    too_few_supporting_works too_few_used_works
    missing_track no_opened_original unavailable_track
    """.split(),
}
_WORDS = {
    "retrieval_mode": {"hybrid"},
    "claim_verification_mode": {"on", "off"},
    "embeddings": {"local", "openrouter"},
    "model": set(MODEL_NAMES),
    "mode": {item.value for item in ResearchMode},
    "origin": {item.value for item in Origin},
    "status": {item.value for item in (*TrackStatus, *VerificationStatus)},
}


class SeriesError(ValueError):
    """A refusal whose message never repeats a part of the input."""


def _code(value: object) -> str:
    """Pass on known codes only, never a message."""
    if isinstance(value, str) and (value in _CODES or _HTTP.fullmatch(value)):
        return value
    return "unknown"


def _field(key: str, value: Any) -> Any:
    """Return a known word or a plain number, and refuse everything else."""
    if key == "gapReviewFailed":
        valid = type(value) is bool
    elif key in _WORDS:
        valid = isinstance(value, str) and value in _WORDS[key]
    elif key in {"cost_usd", "credits"}:
        # Only a price may be unknown.
        valid = (value is None and key == "cost_usd") or (
            type(value) in {int, float} and 0 <= value <= 10**12
        )
    else:
        valid = type(value) is int and 0 <= value <= 10**12
    if not valid:
        raise SeriesError("A result has an invalid field.")
    return value


def _row(row: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    return {key: _field(key, row[key]) for key in keys}


def configuration(result: Mapping[str, Any]) -> dict[str, Any]:
    """Return everything that must match before runs may share one median."""
    setup = result["setup"]
    if setup["retrieval_mode"] != "hybrid":
        raise SeriesError("Only hybrid runs belong to this series.")
    config = _row(setup, ("retrieval_mode", "claim_verification_mode", "embeddings"))
    config["scope"] = _row(setup["scope"], ("catalog", "abstracts", "notes"))
    if "case" in result:
        config["case"] = result["case"] if result["case"] in CASES else "unknown"
    if metrics := result.get("metrics"):
        graph = metrics["manifest"]["graph_version"]
        if not _GRAPH.fullmatch(graph):
            raise SeriesError("A result has an invalid field.")
        config |= {**_row(metrics, ("model", "mode")), "graph": graph}
    return config


def _versions(result: Mapping[str, Any]) -> dict[str, set[str]]:
    """Collect prompt, model and corpus versions by name.

    A fallback to word search is a result of the run, not another setup.
    """
    manifest = (result.get("metrics") or {}).get("manifest", {})
    versions: dict[str, set[str]] = {}
    for item in manifest.get("artifacts", []):
        if "-vectors" not in item["name"]:
            versions.setdefault(item["name"], set()).add(item["version"])
    return versions


def _common(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge the configurations and refuse any difference between them."""
    merged: dict[str, Any] = {}
    versions: dict[str, set[str]] = {}
    for result in results:
        # A track that never started reports no version. That is not a difference.
        for name, found in _versions(result).items():
            if versions.setdefault(name, found) != found:
                raise SeriesError("The runs used different prompts, models or data.")
        for key, value in configuration(result).items():
            if merged.setdefault(key, value) != value:
                raise SeriesError(f"The runs differ in {key}.")
    ids = [
        result["metrics"]["manifest"]["run_id"]
        for result in results
        if result.get("metrics")
    ]
    if len(set(ids)) < len(ids):
        raise SeriesError("The same run was passed twice.")
    return merged


def _spending(result: Mapping[str, Any]) -> dict[str, Any]:
    """Keep unknown amounts as null. Embeddings are already part of the usage."""
    metrics = result.get("metrics") or {}

    def pick(name: str, keys: tuple[str, ...]) -> dict[str, Any] | None:
        row = metrics.get(name)
        return _row(row, keys) if row else None

    duration = metrics.get("duration_ms")
    return {
        "duration_ms": None if duration is None else _field("duration_ms", duration),
        "usage": pick("usage", USAGE),
        "embeddings_included_in_usage": pick("embedding_usage", USAGE),
        "web_usage": pick("web_usage", WEB_USAGE),
    }


def _second_reading(result: Mapping[str, Any]) -> dict[str, Any] | None:
    """Describe the optional second look at one work, or None if there was no call.

    The work is already part of the selected and assessed ones.
    """
    outcomes = [
        item["outcome"]
        for item in result["metrics"]["operations"]
        if item["operation"] == "evidence.reread"
    ]
    if not outcomes:
        return None
    saved = result["trace"].get("synthesis", {}).get("second_reading", {})
    # A failed call has no findings to count, so those keys stay missing.
    keys = [key for key in ("open_points", "added", "replaced") if key in saved]
    failed = sum(outcome != "succeeded" for outcome in outcomes)
    return {"calls": len(outcomes), "failed_calls": failed, **_row(saved, keys)}


def summarize_run(result: Mapping[str, Any]) -> dict[str, Any]:
    """Reduce one run to numbers, and keep a failed run visible."""
    row: dict[str, Any] = {"completed": False, **_spending(result)}
    if result.get("error") or "report" not in result:
        return row | {"error": _code(result.get("error"))}
    data = dict(result)
    # The saved list also holds the general checks, so nothing is dropped here.
    failed = [
        *map(_code, result.get("failed_checks", [])),
        *acceptance_failures(data),
        *track_failures(data, strict=False),
    ]
    row["failed_checks"] = list(dict.fromkeys(failed))
    try:
        trace = record(result)
    except (KeyError, ValueError):
        return row | {"error": "evidence_not_recordable"}

    counts, setup = provenance(data), result["setup"]
    corpus = Path() if setup["scope"]["abstracts"] else None
    active = [
        found == wanted
        for found, wanted in zip(
            (counts["vectors"], counts["corpus_vectors"]),
            expected_vectors(setup["embeddings"], corpus),
        )
    ]
    sources = trace["sources"]
    rounds = [_row(item, item) for item in trace["rounds"]]

    def known(key: str) -> int | None:
        values = [item.get(key) for item in sources]
        return None if None in values else _field(key, sum(values))

    review = trace["evaluation"]
    reads = [
        item["outcome"] != "succeeded"
        for item in trace["metrics"]["operations"]
        if item["operation"] == "evidence.read"
    ]
    unknown = sum(not isinstance(item.get("secondary"), bool) for item in sources)
    return row | {
        "completed": True,
        "verification": _row(
            review["claim_verification"], review["claim_verification"]
        ),
        "sources": {
            # A selected work may lack an assessment, for example after a failed read.
            "selected": len(sources),
            "assessed": _row(review["evidence_assessment"], ASSESSMENT)[
                "assessed_count"
            ],
            "failed_read_calls": sum(reads) if reads else None,
            "cited": known("cited"),
            "used": known("used"),
            "secondary": sum(item.get("secondary") is True for item in sources),
            "secondary_unknown": unknown,
            "secondary_unknown_ratio": round(unknown / len(sources), 3)
            if sources
            else None,
        },
        "second_reading": _second_reading(result),
        # An active encoder and a cited note are separate facts. A report may
        # cite the originals instead of the notes that led to them.
        "requested_encoder_active": {
            "notes": active[0],
            "abstracts": active[1] if corpus else None,
        },
        "note_cited": counts["with_passage_cited"] > 0,
        "tracks": [_row(item, item) for item in trace["tracks"]],
        "failed_searches": _field(
            "failed", sum(item["failed"] for item in trace["searches"])
        ),
        "rounds": rounds,
        "opened_in_every_round": bool(rounds)
        and all(item["opened"] for item in rounds),
    }


def summarize(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate exactly three comparable runs without declaring a release."""
    if len(results) != RUNS:
        raise SeriesError(f"ADR 0005 needs exactly {RUNS} runs.")
    config = _common(results)
    runs = [summarize_run(result) for result in results]
    completed = all(run["completed"] for run in runs)
    # A run with an unknown price must not count as free.
    reported = [(run["usage"] or {}).get("cost_usd") for run in runs]
    costs = [float(cost) for cost in reported if cost is not None]
    web = [run["web_usage"] for run in runs]
    middle = median([float(run["duration_ms"]) for run in runs]) if completed else None
    priced = len(costs) == RUNS
    checked = config["claim_verification_mode"] == "on"
    return {
        "configuration": config,
        "completed_runs": sum(run["completed"] for run in runs),
        "median_duration_ms": middle,
        "median_cost_usd": median(costs) if completed and priced else None,
        "total_cost_usd": sum(costs) if priced else None,
        # Credits are billed separately. The sum is a lower bound if incomplete.
        "web_credits": sum(item["credits"] for item in web if item),
        "web_credits_complete": all(
            item and not item["unreported_calls"] for item in web
        ),
        # Null means that these runs cannot answer the question.
        "criteria": {
            "no_failed_check_in_any_run": (
                completed and not any(run["failed_checks"] for run in runs)
                if checked
                else None
            ),
            "median_at_most_150_s": middle <= MAX_MEDIAN_MS
            if middle is not None
            else None,
            "every_run_at_most_0_05_usd": (
                False
                if any(cost > MAX_COST_USD for cost in costs)
                else True
                if priced
                else None
            ),
        },
        "still_open": UNPROVEN,
        "runs": runs,
    }


def main() -> int:
    """Print the comparison, or explain a refusal without naming a file."""
    parser = argparse.ArgumentParser(
        description="Compare three saved joint runs offline."
    )
    parser.add_argument("results", type=Path, nargs=RUNS)
    args = parser.parse_args()
    try:
        summary = summarize(
            [json.loads(path.read_text("utf-8")) for path in args.results]
        )
        text = json.dumps(summary, indent=2, allow_nan=False)
    except SeriesError as exc:
        parser.error(str(exc))
    except OSError:
        parser.error("A result cannot be read.")
    except (
        LookupError,
        TypeError,
        AttributeError,
        ValueError,
        ArithmeticError,
        RecursionError,
    ):
        # The original message could repeat a part of the file.
        parser.error("A result is not valid JSON, lacks a field or has a wrong type.")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
