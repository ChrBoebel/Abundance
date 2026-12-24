"""Test the paired comparison of web and hybrid runs with the shared fixture."""

import json
import sys

import pytest

from evals import paired_runs
from tests.joint_run import PRIVATE, joint_result

PROMPTS = [
    {"kind": "graph", "name": "abundance-research", "version": "research-graph-v14"},
    {"kind": "prompt", "name": "claim-verification", "version": "v6"},
]


def hybrid_run(number=1, case="hybrid-work"):
    """Return a joint run with three tracks and one cited note."""
    run = joint_result()
    run["case"] = case
    run["setup"] |= {
        "retrieval_mode": "hybrid",
        "claim_verification_mode": "on",
        "embeddings": "openrouter",
    }
    manifest = run["metrics"]["manifest"]
    manifest["run_id"] = f"{PRIVATE}-hybrid-{number}"
    manifest["artifacts"] = [
        *PROMPTS,
        *({"kind": "model", **item} for item in manifest["artifacts"]),
        {"kind": "dataset", "name": "local-corpus", "version": "v1"},
    ]
    return run


def web_run(number=1, case="hybrid-work"):
    """Return the same report from a run that only searched the web."""
    run = hybrid_run(number, case)
    run["setup"] = {
        "retrieval_mode": "web",
        "claim_verification_mode": "on",
        "provider_max_retries": 0,
    }
    run["metrics"]["manifest"] |= {
        "run_id": f"{PRIVATE}-web-{number}",
        "artifacts": [*PROMPTS],
    }
    for item in run["report"]["evidence"]:
        item["origins"] = ["web"]
        item.pop("passage", None)
    run["report"]["evidence"][3] |= {"title": "Other", "url": "https://example.org/other"}
    run["report"]["tracks"] = run["report"]["tracks"][2:]
    run["trace"]["searches"] = run["trace"]["searches"][2:]
    run["trace"]["rounds"][0] |= {"leads": 0, "opened": 0}
    return run


def failed_run(run, error="rate_limited"):
    return {key: run[key] for key in ("case", "setup", "metrics")} | {"error": error}


def test_both_modes_stand_side_by_side_without_a_score():
    summary = paired_runs.compare([(web_run(), hybrid_run())])
    assert summary["configuration"] == {
        "claim_verification_mode": "on",
        "model": "deepseek-v4.1-flash-1214",
        "mode": "quick",
        "graph": "research-graph-v14",
        "provider_max_retries": 0,
        "hybrid_only": {
            "embeddings": "openrouter",
            "scope": {"catalog": 1000, "abstracts": 500, "notes": 16},
        },
    }
    assert summary["cases_without_runs"] == ["coding-assistants", "class-size"]
    [case] = summary["cases"]
    [pair] = case["pairs"]
    assert case["case"] == "hybrid-work"
    assert pair["selected_works"] == {"in_both": 3, "web_only": 1, "hybrid_only": 1}
    web, hybrid = pair["web"], pair["hybrid"]
    assert web["searches"] == {"queries": 1, "counter_queries": 0, "failed": 0}
    assert hybrid["searches"]["queries"] == 3
    for side in (web, hybrid):
        assert (side["sources"]["selected"], side["sources"]["secondary"]) == (4, 1)
        assert side["citations"] == {"pairs": 4, "with_bound_quote": 4}
        assert side["counter_evidence"] == {"objections": 1, "not_checked": 0, "sources": 1}
        assert side["calls"] == {"measured": 5, "failed": 0}
        assert side["usage"]["cost_usd"] == 0.02 and side["duration_ms"] == 90_000
        assert side["failed_checks"] == []
    assert web["bundled_notes"] == {"selected": 0, "cited": 0}
    assert hybrid["bundled_notes"] == {"selected": 1, "cited": 1}
    assert hybrid["works_from_local_tracks_only"] == {"selected": 1, "cited": 1}
    # A web run has no encoder, and its output must not claim one.
    assert "requested_encoder_active" not in web and "note_cited" not in web


def test_failed_run_and_unknown_values_stay_visible():
    web, hybrid = web_run(), hybrid_run()
    web["metrics"]["operations"][0]["outcome"] = "failed"
    web["metrics"]["usage"] |= {"priced_calls": 8, "cost_usd": None}
    refused = {"error": "http_503", "setup": hybrid_run()["setup"]}
    for item in hybrid["report"]["evidence"]:
        del item["cited"], item["secondary"]
    summary = paired_runs.compare(
        [(failed_run(web), hybrid), (web_run(2), refused)],
    )
    first, second = summary["cases"][0]["pairs"]
    assert (first["web"]["completed"], first["web"]["error"]) == (False, "rate_limited")
    assert first["web"]["calls"] == {"measured": 5, "failed": 1}
    assert first["web"]["usage"]["cost_usd"] is None
    assert first["selected_works"] is second["selected_works"] is None
    assert first["hybrid"]["sources"]["cited"] is None
    assert first["hybrid"]["sources"]["secondary_unknown"] == 4
    assert second["hybrid"]["error"] == "http_503"
    assert second["hybrid"]["versions_checked"] is False
    assert second["hybrid"]["calls"] is second["hybrid"]["duration_ms"] is None


def test_second_reading_reaches_the_side_that_had_one():
    hybrid = hybrid_run()
    operations = hybrid["metrics"]["operations"]
    operations.append(operations[0] | {"operation": "evidence.reread"})
    counts = {"open_points": 1, "added": 0, "replaced": 1}
    hybrid["trace"]["synthesis"] = {"second_reading": counts | {"failed": 0}}
    [case] = paired_runs.compare([(web_run(), hybrid)])["cases"]
    [pair] = case["pairs"]
    assert pair["web"]["second_reading"] is None
    assert pair["hybrid"]["second_reading"] == {"calls": 1, "failed_calls": 0, **counts}
    assert pair["hybrid"]["sources"]["selected"] == 4


def test_unchecked_objection_is_not_counted_as_checked():
    hybrid = hybrid_run()
    hybrid["report"]["claims"][2]["counter_evidence"][0]["verdict"] = "not_checked"
    [case] = paired_runs.compare([(web_run(), hybrid)])["cases"]
    assert case["pairs"][0]["hybrid"]["counter_evidence"]["not_checked"] == 1


def _artifact(run, index, **changes):
    artifacts = run["metrics"]["manifest"]["artifacts"]
    artifacts[index] = artifacts[index] | changes


@pytest.mark.parametrize(
    "change",
    [
        lambda web, hybrid: web["setup"].pop("provider_max_retries"),
        lambda web, hybrid: web["setup"].update(provider_max_retries=2),
        lambda web, hybrid: hybrid["setup"].update(provider_max_retries=1),
        lambda web, hybrid: web["setup"].update(claim_verification_mode="off"),
        lambda web, hybrid: [
            run["setup"].update(claim_verification_mode="off") for run in (web, hybrid)
        ],
        lambda web, hybrid: web["metrics"].update(model="gemini-3.8-flash"),
        lambda web, hybrid: web["metrics"].update(mode="balanced"),
        lambda web, hybrid: web["metrics"]["manifest"].update(graph_version="research-graph-v15"),
        lambda web, hybrid: _artifact(web, 1, version="v7"),
        lambda web, hybrid: web["metrics"]["manifest"]["artifacts"].pop(),
        lambda web, hybrid: [
            run["metrics"]["manifest"].update(artifacts=[]) for run in (web, hybrid)
        ],
        lambda web, hybrid: web.update(case="class-size"),
        lambda web, hybrid: [run.update(case=PRIVATE) for run in (web, hybrid)],
        lambda web, hybrid: [run.pop("case") for run in (web, hybrid)],
        # The same run cannot stand on both sides.
        lambda web, hybrid: web["metrics"]["manifest"].update(
            run_id=hybrid["metrics"]["manifest"]["run_id"]
        ),
        lambda web, hybrid: hybrid["setup"].update(retrieval_mode="web"),
        lambda web, hybrid: web["setup"].update(retrieval_mode="hybrid"),
    ],
)
def test_runs_that_differ_in_more_than_the_tracks_are_refused(change):
    web, hybrid = web_run(), hybrid_run()
    change(web, hybrid)
    with pytest.raises(paired_runs.SeriesError) as exc:
        paired_runs.compare([(web, hybrid)])
    assert PRIVATE not in str(exc.value)


@pytest.mark.parametrize(
    "change",
    [
        lambda run: run["setup"].update(embeddings="local"),
        lambda run: run["setup"]["scope"].update(abstracts=1),
        lambda run: _artifact(run, -1, version="v2"),
        lambda run: run["metrics"]["manifest"].update(run_id=f"{PRIVATE}-hybrid-1"),
    ],
)
def test_all_pairs_share_one_setup(change):
    second = hybrid_run(2, "class-size")
    pairs = [(web_run(), hybrid_run()), (web_run(2, "class-size"), second)]
    assert [row["case"] for row in paired_runs.compare(pairs)["cases"]] == [
        "hybrid-work",
        "class-size",
    ]
    change(second)
    with pytest.raises(paired_runs.SeriesError):
        paired_runs.compare(pairs)


def test_command_prints_counts_only(monkeypatch, tmp_path, capsys):
    web, hybrid = tmp_path / "web.json", tmp_path / "hybrid.json"
    web.write_text(json.dumps(web_run() | {"failed_checks": [f"{PRIVATE} message"]}))
    hybrid.write_text(json.dumps(hybrid_run()))

    def start(*paths):
        monkeypatch.setattr(sys, "argv", ["paired", *map(str, paths)])
        return paired_runs.main()

    assert start(web, hybrid) == 0
    text = capsys.readouterr().out
    for hidden in (PRIVATE, "http", "Statement", "Copilot", "note-peng", "trial", str(tmp_path)):
        assert hidden not in text
    assert json.loads(text)["cases"][0]["pairs"][0]["web"]["failed_checks"] == ["unknown"]

    broken = tmp_path / "broken.json"
    broken.write_text(PRIVATE)
    for paths in ((web,), (web, web), (hybrid, web), (web, broken), (web, tmp_path / "none")):
        with pytest.raises(SystemExit) as exc:
            start(*paths)
        output = capsys.readouterr()
        assert exc.value.code == 2 and not output.out
        assert PRIVATE not in output.err and str(tmp_path) not in output.err
