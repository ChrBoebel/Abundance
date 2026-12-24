"""Export one finished live run as compact public evidence.

Reads a result of `evals.live_comparison`, makes no request and prints JSON.
The file includes search counts, sources and verdicts. It omits generated
queries, quotes, summaries, errors and internal IDs. Pass `--statements`
only after reviewing the claims.

    python -m evals.record_run evals/results/live-….json > recorded-run.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from abundance_research.adapters import ModelCatalog
from abundance_research.persistence import validated_claim_checks
from evals.live_comparison import CASES, MIN_USED_WORKS, all_unchecked, provenance

# Names for readers. The frontend shows the same ones in lib/model-catalog.ts.
MODEL_NAMES = {
    "deepseek-v4.1-flash-1214": "DeepSeek V4.1 Flash 1214",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gpt-6.1-terra": "GPT-6.1 Terra",
    "claude-sonnet-5.6": "Claude Sonnet 5.6",
    "glm-5.3-free": "GLM 5.3 Free",
    "deepseek-v4-flash": "DeepSeek V4 Flash 0731",
    "gemini": "Gemini 2.5 Flash Lite",
    "deepseek": "DeepSeek V3.2",
}
USAGE = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "model_calls",
    "priced_calls",
    "cost_usd",
)
WEB_USAGE = (
    "search_calls",
    "extract_calls",
    "fallback_searches",
    "failed_calls",
    "urls_requested",
    "urls_extracted",
    "credits",
    "unreported_calls",
)
EVALUATION = (
    "total_claims",
    "total_sources",
    "claim_evidence_coverage",
    "challenged_claim_ratio",
    "primary_source_ratio",
    "broken_evidence_links",
    "open_question_count",
)
ASSESSMENT = ("status", "assessed_count", "evidence_count")
VERIFICATION = (
    "status",
    "claim_count",
    "verified_claim_count",
    "pair_count",
    "verified_pair_count",
    "supported_claim_count",
    "contradicted_claim_count",
    "insufficient_claim_count",
    "unverifiable_claim_count",
    "not_checked_claim_count",
)
TRACK = ("origin", "status", "query_count", "hit_count", "opened_count", "used_count")
SEARCH = ("origin", "round", "relation", "hits", "leads", "failed")
ROUND = ("round", "leads", "opened", "followUps")
# The only results that a report publishes for an objection.
COUNTER_VERDICTS = {"supports", "not_checked"}
PASSAGE = ("text_basis", "document_id", "start", "end")
_SECRET_PARAMETER = re.compile(
    r"key|token|auth|secret|passw|signature|credential|session|jwt|^(?:sig|sid|code|x-amz-.*|x-goog-.*)$",
    re.IGNORECASE,
)


def _pick(row: Mapping[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Copy named fields only, and fail if one is missing."""
    return {key: row[key] for key in keys}


def public_url(url: str) -> str:
    """Remove credentials and fragments. Drop a query that may carry access data."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("A source has no public web address.")
    names = [name for name, _ in parse_qsl(parts.query, keep_blank_values=True)]
    query = "" if any(map(_SECRET_PARAMETER.search, names)) else parts.query
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, query, ""))


def _milliseconds(start: str, moment: str) -> int:
    delta = datetime.fromisoformat(moment) - datetime.fromisoformat(start)
    return max(0, round(delta.total_seconds() * 1000))


def _metrics(metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Keep timing, tokens, cost and credits without span or run IDs."""
    started = metrics["manifest"]["started_at"]
    web = metrics.get("web_usage")
    return {
        **_pick(metrics, ("duration_ms", "event_count", "evidence_count", "claim_count")),
        **_pick(metrics, ("model", "mode")),
        "stage_duration_ms": {},
        "operations": [
            {
                "operation": item["operation"],
                "start_ms": _milliseconds(started, item["started_at"]),
                "duration_ms": item["duration_ms"],
                "outcome": item["outcome"],
            }
            for item in metrics["operations"]
        ],
        "usage": _pick(metrics["usage"], USAGE),
        "embedding_usage": _pick(metrics["embedding_usage"], USAGE),
        **({"web_usage": _pick(web, WEB_USAGE)} if web else {}),
    }


def _models(metrics: Mapping[str, Any]) -> list[dict[str, str]]:
    """Name every chat model in the order of its first call."""
    used = [item.get("model") for item in metrics["operations"]]
    aliases = dict.fromkeys(alias for alias in (metrics["model"], *used) if alias)
    return [
        {"alias": alias, "id": ModelCatalog.resolve(alias), "name": MODEL_NAMES[alias]}
        for alias in aliases
    ]


def encoder_name(version: str | None) -> str | None:
    """Name the embedding model of one corpus, or None for word search."""
    if version is None or version == "lexical-only":
        return None
    if version.startswith("openrouter-intfloat-multilingual-e5-large"):
        return "Multilingual E5 Large (OpenRouter)"
    if version.startswith("e5-"):
        return "Multilingual E5 Small (lokal)"
    raise ValueError("The run used an unknown embedding model.")


def _checks(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return the pairs behind the verdicts, or none if verification was off."""
    report, evaluation = result["report"], result["evaluation"]
    if evaluation["claim_verification"]["status"] == "disabled":
        if not all_unchecked(dict(result)):
            raise ValueError("A run without verification shows a claim as checked.")
        return []
    checks = validated_claim_checks(result.get("claim_checks"), report, evaluation)
    if checks is None:
        raise ValueError("The checked pairs are missing or do not match the report.")
    bound = {
        row["claim_id"]
        for row in checks
        if row["verdict"] == "supports" and row["has_exact_quote"]
    }
    if any(item["verdict"] == "supports" and item["id"] not in bound for item in report["claims"]):
        raise ValueError("A confirmed claim has no bound source.")
    return checks


def _objections(claim: Mapping[str, Any], names: Mapping[str, str]) -> dict[str, Any]:
    """Name the sources of all objections and keep unchecked ones recognizable."""
    counter: dict[str, None] = {}
    verdicts: dict[str, str] = {}
    for item in claim["counter_evidence"]:
        verdict = item.get("verdict")
        if verdict is not None and verdict not in COUNTER_VERDICTS:
            raise ValueError("An objection has an unexpected verdict.")
        for key in item["evidence_ids"]:
            counter[names[key]] = None
            # One unchecked use is enough, since the export does not list objections.
            if verdict and verdicts.get(names[key]) != "not_checked":
                verdicts[names[key]] = verdict
    return {"counter": list(counter), **({"counterVerdicts": verdicts} if verdicts else {})}


def _optional(row: Mapping[str, Any], kind: type, *keys: str) -> dict[str, Any]:
    """Copy fields of newer reports. A missing value stays unknown."""
    values = {key: row[key] for key in keys if row.get(key) is not None}
    # `type` keeps True from passing as a count.
    if {type(value) for value in values.values()} - {kind} or min(values.values(), default=0) < 0:
        raise ValueError("An optional field has a wrong type.")
    return values


def _track(row: Mapping[str, Any]) -> dict[str, Any]:
    """Copy the counts of one search track."""
    track = {**_pick(row, TRACK), **_optional(row, int, "read_count", "cited_count")}
    if "read_count" in track and track["read_count"] > track["opened_count"]:
        raise ValueError("A search track has more evaluated than opened works.")
    return track


def _round(row: Mapping[str, Any], operations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Tell a failed or skipped gap review from one that found nothing.

    A failed review has no count. A skipped one has neither field.
    """
    counts = _pick(row, ROUND)
    gaps = _optional(row, int, "gaps")
    review = _optional(row, bool, "gapReviewFailed")
    # Older results always hold a count. Their operations tell whether a review ran.
    outcomes = [item["outcome"] for item in operations if item["operation"] == "evidence.gaps"]
    if not review and counts["round"] == 1 and outcomes:
        review = {"gapReviewFailed": "succeeded" not in outcomes}
    failed = review.get("gapReviewFailed")
    if (failed and gaps.get("gaps")) or (failed is False and not gaps):
        raise ValueError("The gap count does not match the outcome of the gap review.")
    # Without a successful review, a zero proves nothing.
    return {**counts, **(gaps if failed is False or gaps.get("gaps") else {}), **review}


def record(result: Mapping[str, Any], *, statements: bool = False) -> dict[str, Any]:
    """Project one joint run and refuse a result that cannot prove its numbers."""
    if result.get("error") or not {"report", "metrics", "trace", "setup"} <= result.keys():
        raise ValueError("The result is not a complete joint run.")
    if result["case"] not in CASES:
        raise ValueError("Only the fixed public questions can be recorded.")
    report, evaluation, metrics = result["report"], result["evaluation"], result["metrics"]
    checks = _checks(result)
    origin = provenance(dict(result))
    if origin["linked"] != origin["with_passage"]:
        raise ValueError("A passage does not match the bundled notes.")

    names = {item["id"]: f"S{number}" for number, item in enumerate(report["evidence"], 1)}
    rows = {(row["claim_id"], row["evidence_id"]): row for row in checks}
    sources = [
        {
            "id": names[item["id"]],
            "title": item["title"],
            "url": public_url(item["url"]),
            "origins": list(item["origins"]),
            "used": item["used"],
            **_optional(item, bool, "cited", "secondary", "read"),
            **({"passage": _pick(item["passage"], PASSAGE)} if item.get("passage") else {}),
        }
        for item in report["evidence"]
    ]
    claims = []
    for number, claim in enumerate(report["claims"], 1):
        pairs = []
        for evidence_id in claim["evidence_ids"]:
            row = rows.get((claim["id"], evidence_id))
            pairs.append(
                {
                    "source": names[evidence_id],
                    "verdict": row["verdict"] if row else "not_checked",
                    "bound": bool(row and row["has_exact_quote"]),
                }
            )
        claims.append(
            {
                "id": f"A{number}",
                "verdict": claim["verdict"],
                **({"statement": claim["statement"]} if statements else {}),
                "pairs": pairs,
                **_objections(claim, names),
            }
        )
    return {
        "recordedAt": metrics["manifest"]["started_at"],
        "question": CASES[result["case"]].inquiry,
        "graph": metrics["manifest"]["graph_version"],
        "metrics": _metrics(metrics),
        "evaluation": {
            **_pick(evaluation, EVALUATION),
            "evidence_assessment": _pick(evaluation["evidence_assessment"], ASSESSMENT),
            "claim_verification": _pick(evaluation["claim_verification"], VERIFICATION),
        },
        "sourceUse": {"used": sum(item["used"] for item in sources), "minimum": MIN_USED_WORKS},
        "models": _models(metrics),
        "scope": _pick(result["setup"]["scope"], ("catalog", "abstracts", "notes")),
        "encoders": {
            "abstracts": encoder_name(origin["corpus_vectors"]),
            "notes": encoder_name(origin["vectors"]),
        },
        "tracks": [_track(row) for row in report["tracks"]],
        "searches": [_pick(row, SEARCH) for row in result["trace"]["searches"]],
        "rounds": [_round(row, metrics["operations"]) for row in result["trace"]["rounds"]],
        "sources": sources,
        "claims": claims,
    }


def main() -> int:
    """Print the export and name failed acceptance checks separately."""
    parser = argparse.ArgumentParser(description="Export one finished live run as JSON.")
    parser.add_argument("result", type=Path)
    parser.add_argument(
        "--statements",
        action="store_true",
        help="Include the claim sentences. Review them first.",
    )
    args = parser.parse_args()
    try:
        result = json.loads(args.result.read_text(encoding="utf-8"))
        exported = record(result, statements=args.statements)
    except KeyError as exc:
        parser.error(f"The result lacks the field {exc}.")
    except ValueError as exc:
        # A JSON or date error could repeat a part of the file.
        parser.error(str(exc) if type(exc) is ValueError else "The result cannot be read.")
    if result["evaluation"]["claim_verification"]["status"] == "disabled":
        sys.stderr.write("Note: verification was off. All claims are marked as not checked.\n")
    if failed := result.get("failed_checks"):
        sys.stderr.write(f"Warning: this run failed {', '.join(failed)}.\n")
    sys.stdout.write(json.dumps(exported, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
