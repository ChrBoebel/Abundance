"""Compare saved web and hybrid runs of the same fixed questions side by side.

Reads results of `evals.live_comparison`, makes no request and prints JSON with
counts, states and cost. It names no winner and calculates no score. A few runs
per question describe these runs only, because plans and web results vary.

Pass the files in pairs, always the web run first. Web runs need `--no-retries`,
since hybrid runs never repeat a refused model call.

    python -m evals.paired_runs web.json hybrid.json [web-2.json hybrid-2.json …]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from abundance_research.application.works import WorkIndex, work_key
from evals.joint_series import SeriesError, configuration, summarize_run
from evals.live_comparison import CASES
from evals.record_run import record

SHARED = ("claim_verification_mode", "model", "mode", "graph")
# Web runs have one track and no leads. The counts per track show the same facts.
TRACK_CHECKS = {"missing_track", "no_opened_original", "unavailable_track"}
# These fields rest on a model or a fixed check, not on a comparison by a person.
AUTOMATIC = ["verification", "failed_checks", "sources.used", "sources.secondary"]

Run = Mapping[str, Any]


def _recordable(result: Run) -> dict[str, Any]:
    """Describe a web run as a joint run that had no local documents."""
    setup = result["setup"]
    if setup["retrieval_mode"] == "web":
        scope = {"catalog": 0, "abstracts": 0, "notes": 0}
        setup = {**setup, "retrieval_mode": "hybrid", "embeddings": "local", "scope": scope}
    return {**result, "setup": setup}


def _behavior(result: Run) -> set[tuple[str, str, str]]:
    """Return graph, prompt and model versions. The searched data differ on purpose."""
    return {
        (item["kind"], item["name"], item["version"])
        for item in result["metrics"]["manifest"]["artifacts"]
        if item["kind"] != "dataset" and "-vectors" not in item["name"]
    }


def _datasets(result: Run) -> set[tuple[str, str]]:
    return {
        (item["name"], item["version"])
        for item in result["metrics"]["manifest"]["artifacts"]
        if item["kind"] == "dataset"
    }


def _same(values: Sequence[Any], message: str) -> None:
    if any(value != values[0] for value in values[1:]):
        raise SeriesError(message)


def _configuration(pairs: Sequence[tuple[Run, Run]]) -> dict[str, Any]:
    """Require one common setup, in which only the search tracks differ."""
    for web, hybrid in pairs:
        if (web["setup"]["retrieval_mode"], hybrid["setup"]["retrieval_mode"]) != ("web", "hybrid"):
            raise SeriesError("Every pair needs a web run first and a hybrid run second.")
        # Hybrid runs always use zero and older ones do not state it.
        if web["setup"].get("provider_max_retries") != 0 or hybrid["setup"].get(
            "provider_max_retries", 0
        ):
            raise SeriesError("Both runs must work without retries. Use --no-retries for web.")
    runs = [run for pair in pairs for run in pair]
    shared: dict[str, Any] = {}
    for run in runs:
        for key, value in configuration(_recordable(run)).items():
            if key in SHARED and shared.setdefault(key, value) != value:
                raise SeriesError(f"The runs differ in {key}.")
    if shared["claim_verification_mode"] != "on":
        raise SeriesError("Both runs need --verify-claims.")
    local = [configuration(hybrid) for _, hybrid in pairs]
    _same([row["embeddings"] for row in local], "The hybrid runs differ in embeddings.")
    _same([row["scope"] for row in local], "The hybrid runs differ in scope.")

    # A run that failed early has no manifest. Its row says so.
    measured = [run for run in runs if run.get("metrics")]
    if not all(map(_behavior, measured)):
        raise SeriesError("A result does not name its versions.")
    _same([_behavior(run) for run in measured], "The runs used different prompts or models.")
    # A track that never started reports no version. That is not a difference.
    data: dict[str, str] = {}
    for name, version in (item for run in measured for item in _datasets(run)):
        if data.setdefault(name, version) != version:
            raise SeriesError("The runs used different data.")
    ids = [run["metrics"]["manifest"]["run_id"] for run in measured]
    if len(set(ids)) < len(ids):
        raise SeriesError("The same run was passed twice.")
    return {
        **shared,
        "provider_max_retries": 0,
        "hybrid_only": {key: local[0][key] for key in ("embeddings", "scope")},
    }


def _case(web: Run, hybrid: Run) -> str:
    """Name the fixed question. A refused request does not repeat it."""
    names = {run["case"] for run in (web, hybrid) if "case" in run}
    if len(names) != 1 or not names <= CASES.keys():
        raise SeriesError("Both runs of a pair need the same fixed question.")
    return str(names.pop())


def _calls(result: Run) -> dict[str, int] | None:
    """Count measured model, search and opening calls, also for a failed run."""
    operations = (result.get("metrics") or {}).get("operations")
    if not operations:
        return None
    failed = sum(item["outcome"] != "succeeded" for item in operations)
    return {"measured": len(operations), "failed": failed}


def summarize_side(result: Run) -> dict[str, Any]:
    """Reduce one run to the counts that both modes share."""
    web = result["setup"]["retrieval_mode"] == "web"
    data = _recordable(result)
    row = summarize_run(data)
    row["versions_checked"] = bool(result.get("metrics"))
    row["calls"] = _calls(result)
    if "failed_checks" in row:
        row["failed_checks"] = [code for code in row["failed_checks"] if code not in TRACK_CHECKS]
    if not row["completed"]:
        return row
    if web:
        # A web run has no notes and no leads to open.
        for key in ("requested_encoder_active", "note_cited", "opened_in_every_round"):
            del row[key]
    trace = record(data)
    sources, claims, searches = trace["sources"], trace["claims"], trace["searches"]
    pairs = [pair for claim in claims for pair in claim["pairs"]]
    objections = [item for claim in result["report"]["claims"] for item in claim["counter_evidence"]]
    cited = {pair["source"] for pair in pairs} | {name for claim in claims for name in claim["counter"]}

    def group(names: set[str]) -> dict[str, int]:
        return {"selected": len(names), "cited": len(names & cited)}

    return row | {
        "searches": {
            "queries": len(searches),
            "counter_queries": sum(item["relation"] == "challenges" for item in searches),
            "failed": row.pop("failed_searches"),
        },
        "claims": len(claims),
        "citations": {
            "pairs": len(pairs),
            "with_bound_quote": sum(pair["bound"] for pair in pairs),
        },
        "counter_evidence": {
            "objections": len(objections),
            # A missing verdict must not pass for a check.
            "not_checked": sum(item.get("verdict") != "supports" for item in objections),
            "sources": len({name for claim in claims for name in claim["counter"]}),
        },
        # The web search did not return these works itself.
        "works_from_local_tracks_only": group(
            {item["id"] for item in sources if "web" not in item["origins"]}
        ),
        "bundled_notes": group({item["id"] for item in sources if "passage" in item}),
    }


def _overlap(web: Run, hybrid: Run) -> dict[str, int]:
    """Count common works with the same identity rules as a run itself."""
    index = WorkIndex()
    found = [
        {
            index.resolve(
                work_key(url=item["url"], title=item["title"]), url=item["url"], title=item["title"]
            )
            for item in run["report"]["evidence"]
        }
        for run in (web, hybrid)
    ]
    return {
        "in_both": len(found[0] & found[1]),
        "web_only": len(found[0] - found[1]),
        "hybrid_only": len(found[1] - found[0]),
    }


def compare(pairs: Sequence[tuple[Run, Run]]) -> dict[str, Any]:
    """Place both modes side by side per question, without an average or a winner."""
    config = _configuration(pairs)
    cases: dict[str, list[dict[str, Any]]] = {}
    for web, hybrid in pairs:
        sides = {"web": summarize_side(web), "hybrid": summarize_side(hybrid)}
        complete = all(side["completed"] for side in sides.values())
        cases.setdefault(_case(web, hybrid), []).append(
            {**sides, "selected_works": _overlap(web, hybrid) if complete else None}
        )
    return {
        "configuration": config,
        "judged_automatically": AUTOMATIC,
        "cases": [{"case": name, "pairs": cases[name]} for name in CASES if name in cases],
        "cases_without_runs": [name for name in CASES if name not in cases],
    }


def main() -> int:
    """Print the comparison, or explain a refusal without naming a file."""
    parser = argparse.ArgumentParser(description="Compare saved web and hybrid runs offline.")
    parser.add_argument(
        "results", type=Path, nargs="+", help="Pairs of files, always the web run first"
    )
    paths = parser.parse_args().results
    if len(paths) % 2:
        parser.error("Pass the files in pairs, always the web run first.")
    try:
        if len({path.resolve() for path in paths}) < len(paths):
            raise SeriesError("The same run was passed twice.")
        runs = [json.loads(path.read_text("utf-8")) for path in paths]
        summary = compare(list(zip(runs[::2], runs[1::2], strict=True)))
        text = json.dumps(summary, indent=2, allow_nan=False)
    except SeriesError as exc:
        parser.error(str(exc))
    except OSError:
        parser.error("A result cannot be read.")
    except (LookupError, TypeError, AttributeError, ValueError, ArithmeticError, RecursionError):
        # The original message could repeat a part of the file.
        parser.error("A result is not valid JSON, lacks a field or has a wrong type.")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
