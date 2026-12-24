"""Test the offline comparison of three joint runs with the shared fixtures."""

import json
import sys

import pytest

from evals import joint_series
from tests.joint_run import PRIVATE, joint_result, unchecked_result


def series(make=joint_result, mode="on"):
    """Return three comparable runs with 90, 100 and 200 seconds."""
    runs = [make() for _ in range(3)]
    for number, (run, duration) in enumerate(
        zip(runs, (90_000, 200_000, 100_000), strict=True)
    ):
        run["setup"] |= {
            "retrieval_mode": "hybrid",
            "claim_verification_mode": mode,
            "embeddings": "openrouter",
        }
        run["metrics"]["manifest"]["artifacts"].append(
            {"name": "verifier", "version": "v6"}
        )
        run["metrics"]["duration_ms"] = duration
        run["metrics"]["manifest"]["run_id"] = f"{PRIVATE}-{number}"
    return runs


def test_three_runs_give_medians_and_leave_the_release_to_people():
    summary = joint_series.summarize(series())
    assert summary["completed_runs"] == 3
    assert summary["median_duration_ms"] == 100_000
    assert summary["median_cost_usd"] == 0.02
    # The embedding cost is part of the usage and must not be added again.
    assert summary["total_cost_usd"] == pytest.approx(0.06)
    assert (summary["web_credits"], summary["web_credits_complete"]) == (7.5, False)
    assert set(summary["criteria"].values()) == {True}
    assert summary["still_open"] == joint_series.UNPROVEN
    run = summary["runs"][0]
    assert run["sources"] == {
        "selected": 4, "assessed": 4, "failed_read_calls": None, "cited": 4,
        "used": 3, "secondary": 1, "secondary_unknown": 0, "secondary_unknown_ratio": 0,
    }  # fmt: skip
    assert run["verification"]["verified_pair_count"] == 4
    assert run["opened_in_every_round"] is True


def test_output_has_no_texts_links_paths_queries_or_ids(monkeypatch, tmp_path, capsys):
    paths = []
    for number, run in enumerate(series()):
        run["failed_checks"] = [f"{PRIVATE} message", "insufficient_topic_focus"]
        run["trace"]["searches"][0]["query"] = PRIVATE
        paths.append(tmp_path / f"{number}.json")
        paths[-1].write_text(json.dumps(run))
    monkeypatch.setattr(sys, "argv", ["series", *map(str, paths)])
    assert joint_series.main() == 0
    text = capsys.readouterr().out
    for hidden in (
        PRIVATE,
        "http",
        "Statement",
        "Copilot",
        "note-peng",
        "trial",
        str(tmp_path),
    ):
        assert hidden not in text
    summary = json.loads(text)
    assert summary["runs"][0]["failed_checks"] == [
        "unknown",
        "insufficient_topic_focus",
    ]
    assert summary["criteria"]["no_failed_check_in_any_run"] is False

    paths[0].write_text(PRIVATE)
    with pytest.raises(SystemExit):
        joint_series.main()
    error = capsys.readouterr().err
    assert PRIVATE not in error and str(tmp_path) not in error


def test_encoder_state_and_cited_note_are_separate_facts():
    runs = series()
    # The report cites another source instead of the note.
    claim = runs[0]["report"]["claims"][0]
    other = runs[0]["report"]["evidence"][1]["id"]
    claim["evidence_ids"] = [other]
    runs[0]["claim_checks"][0]["evidence_id"] = other
    # The second run fell back to word search in the notes.
    runs[1]["metrics"]["manifest"]["artifacts"].append(
        {"name": "local-corpus-vectors", "version": "lexical-only"}
    )
    first, second, _ = joint_series.summarize(runs)["runs"]
    assert first["requested_encoder_active"] == {"notes": True, "abstracts": True}
    assert first["note_cited"] is False
    assert second["requested_encoder_active"] == {"notes": False, "abstracts": True}
    assert second["note_cited"] is True


def test_unknown_price_and_missing_credits_stay_unknown():
    runs = series()
    runs[1]["metrics"]["usage"] |= {"priced_calls": 8, "cost_usd": None}
    runs[2]["metrics"]["web_usage"] = None
    summary = joint_series.summarize(runs)
    assert summary["median_cost_usd"] is summary["total_cost_usd"] is None
    assert summary["criteria"]["every_run_at_most_0_05_usd"] is None
    assert summary["web_credits_complete"] is False
    # One known excess settles the question.
    runs[0]["metrics"]["usage"]["cost_usd"] = 0.06
    assert (
        joint_series.summarize(runs)["criteria"]["every_run_at_most_0_05_usd"] is False
    )


def test_failed_run_stays_visible_and_blocks_the_median():
    runs = series()
    runs[1] = {
        key: runs[1][key] for key in ("case", "setup", "metrics")
    } | {"error": "rate_limited"}  # fmt: skip
    runs[2] = {"error": "http_503", "setup": runs[2]["setup"]}
    summary = joint_series.summarize(runs)
    assert summary["completed_runs"] == 1
    assert [run.get("error") for run in summary["runs"]] == [
        None,
        "rate_limited",
        "http_503",
    ]
    assert summary["runs"][1]["usage"]["cost_usd"] == 0.02
    assert summary["median_duration_ms"] is summary["total_cost_usd"] is None
    assert summary["criteria"]["no_failed_check_in_any_run"] is False


def test_unproven_verdicts_are_named_instead_of_counted():
    runs = series()
    del runs[0]["claim_checks"]
    run = joint_series.summarize(runs)["runs"][0]
    assert (run["completed"], run["error"]) == (False, "evidence_not_recordable")
    assert "missing_claim_checks" in run["failed_checks"]


def test_round_without_an_opened_original_is_reported():
    runs = series()
    empty = {"round": 2, "leads": 3, "opened": 0, "gaps": 0, "followUps": 0}
    runs[0]["trace"]["rounds"].append(empty)
    run = joint_series.summarize(runs)["runs"][0]
    assert run["opened_in_every_round"] is False
    assert "no_opened_original" not in run["failed_checks"]


def test_runs_without_verification_cannot_meet_the_check_criterion():
    summary = joint_series.summarize(series(unchecked_result, "off"))
    assert summary["criteria"]["no_failed_check_in_any_run"] is None
    assert summary["runs"][0]["verification"]["not_checked_claim_count"] == 3


@pytest.mark.parametrize(
    "change",
    [
        lambda run: run.update(case="coding-assistants"),
        lambda run: run["setup"].update(claim_verification_mode="off"),
        lambda run: run["setup"].update(embeddings="local"),
        lambda run: run["setup"].update(
            scope={"catalog": 1, "abstracts": 500, "notes": 16}
        ),
        lambda run: run["setup"].update(retrieval_mode="web"),
        lambda run: run["metrics"].update(model="gemini-3.8-flash"),
        lambda run: run["metrics"]["manifest"].update(
            graph_version="research-graph-v15"
        ),
        lambda run: run["metrics"]["manifest"]["artifacts"].append(
            {"name": "verifier", "version": "v7"}
        ),
        lambda run: run["metrics"]["manifest"].update(run_id=f"{PRIVATE}-0"),
    ],
)
def test_different_or_repeated_runs_are_refused(change):
    runs = series()
    change(runs[2])
    with pytest.raises(ValueError) as exc:
        joint_series.summarize(runs)
    assert PRIVATE not in str(exc.value)


def test_failed_reads_are_selected_but_not_assessed():
    runs = series()
    runs[0]["evaluation"]["evidence_assessment"] |= {
        "status": "partial",
        "assessed_count": 2,
    }
    operations = runs[0]["metrics"]["operations"]
    for outcome in ("succeeded", "succeeded", "failed", "failed"):
        operations.append(
            operations[0] | {"operation": "evidence.read", "outcome": outcome}
        )
    for source in runs[0]["report"]["evidence"][2:]:
        source["secondary"] = None
    summary = joint_series.summarize(runs)
    sources = summary["runs"][0]["sources"]
    assert (sources["selected"], sources["assessed"]) == (4, 2)
    assert sources["failed_read_calls"] == 2
    assert (sources["secondary_unknown"], sources["secondary_unknown_ratio"]) == (
        2,
        0.5,
    )
    # The new counts do not change the criteria.
    assert summary["criteria"]["no_failed_check_in_any_run"] is True


def test_second_reading_is_not_counted_as_another_work():
    runs = series()
    for run, outcome, counts in (
        (runs[0], "succeeded", {"open_points": 2, "added": 1, "replaced": 0, "failed": 0}),
        (runs[1], "failed", {"open_points": 2, "failed": 1}),
    ):
        operations = run["metrics"]["operations"]
        read = operations[0] | {"operation": "evidence.read"}
        operations += [read, read | {"operation": "evidence.reread", "outcome": outcome}]
        run["trace"]["synthesis"] = {"second_reading": counts}
    first, second, third = joint_series.summarize(runs)["runs"]
    assert first["second_reading"] == {
        "calls": 1, "failed_calls": 0, "open_points": 2, "added": 1, "replaced": 0,
    }  # fmt: skip
    assert second["second_reading"] == {"calls": 1, "failed_calls": 1, "open_points": 2}
    # Without a call there is no result, not even a zero.
    assert third["second_reading"] is None
    for run in (first, second):
        assert (run["sources"]["selected"], run["sources"]["assessed"]) == (4, 4)
        assert run["sources"]["failed_read_calls"] == 0
    runs[0]["trace"]["synthesis"]["second_reading"]["added"] = PRIVATE
    with pytest.raises(joint_series.SeriesError) as exc:
        joint_series.summarize(runs)
    assert PRIVATE not in str(exc.value)


def test_new_track_and_round_fields_reach_the_summary():
    runs = series()
    runs[0]["report"]["tracks"][0]["read_count"] = 0
    runs[0]["trace"]["rounds"][0]["gaps"] = 0
    operations = runs[0]["metrics"]["operations"]
    operations.append(
        operations[0] | {"operation": "evidence.gaps", "outcome": "failed"}
    )
    first, second, _ = joint_series.summarize(runs)["runs"]
    assert first["tracks"][0]["read_count"] == 0
    assert first["rounds"][0]["gapReviewFailed"] is True
    assert "gaps" not in first["rounds"][0]
    # Older runs do not know these fields, and nothing is made up for them.
    assert "read_count" not in second["tracks"][0]
    assert "gapReviewFailed" not in second["rounds"][0]


def test_every_known_failure_code_keeps_its_name():
    result = joint_result()
    result["report"] |= {"evidence": [], "tracks": []}
    result["trace"]["rounds"] = []
    result["evaluation"]["claim_verification"] = {}
    codes = {
        *joint_series.acceptance_failures(result),
        *joint_series.track_failures(result, strict=True),
        "http_503",
    }
    assert codes == set(map(joint_series._code, codes))
    # Looks like a code, but no tool writes it.
    assert joint_series._code("private_person") == "unknown"


def run_main(monkeypatch, tmp_path, capsys, runs):
    """Return the exit code and all output of the command line."""
    paths = [tmp_path / f"{number}.json" for number in range(3)]
    for path, run in zip(paths, runs, strict=True):
        path.write_text(json.dumps(run))
    monkeypatch.setattr(sys, "argv", ["series", *map(str, paths)])
    try:
        code = joint_series.main()
    except SystemExit as exc:
        code = exc.code
    output = capsys.readouterr()
    return code, output.out, output.err


def test_extra_fields_never_reach_the_output(monkeypatch, tmp_path, capsys):
    runs = series()
    for run in runs:
        metrics, review = run["metrics"], run["evaluation"]
        for row in (
            run["setup"],
            run["setup"]["scope"],
            metrics,
            metrics["usage"],
            metrics["web_usage"],
            review["claim_verification"],
            review["evidence_assessment"],
            run["report"]["tracks"][0],
            run["trace"]["rounds"][0],
        ):
            row[PRIVATE] = PRIVATE
        run["failed_checks"] = [PRIVATE.lower()]
    code, out, _ = run_main(monkeypatch, tmp_path, capsys, runs)
    assert code == 0 and PRIVATE.lower() not in out.lower()


@pytest.mark.parametrize(
    "value", [PRIVATE, [PRIVATE], {PRIVATE: 1}, True, -1, float("nan")]
)
@pytest.mark.parametrize(
    "path",
    [
        "setup.scope",
        "setup.scope.notes",
        "setup.embeddings",
        "setup.claim_verification_mode",
        "metrics.model",
        "metrics.mode",
        "metrics.duration_ms",
        "metrics.manifest.graph_version",
        "metrics.usage.model_calls",
        "metrics.usage.cost_usd",
        "metrics.embedding_usage.total_tokens",
        "metrics.web_usage.credits",
        "evaluation.claim_verification.pair_count",
        "evaluation.evidence_assessment.assessed_count",
        "report.tracks.0.status",
        "report.tracks.0.cited_count",
        "report.tracks.0.read_count",
        "trace.rounds.0.opened",
    ],
)
def test_malformed_fields_are_refused_without_an_echo(
    monkeypatch, tmp_path, capsys, path, value
):
    runs = series()
    # The same defect in every run must not pass as a common configuration.
    for run in runs:
        *parents, last = path.split(".")
        for key in parents:
            run = run[int(key)] if key.isdigit() else run[key]
        run[last] = value
    code, out, err = run_main(monkeypatch, tmp_path, capsys, runs)
    assert PRIVATE not in out + err and str(tmp_path) not in out + err
    # The recorder may already reject the evidence. The run then stays visible.
    assert (code == 2 and not out) or json.loads(out)["completed_runs"] == 0


def test_free_text_as_a_search_state_is_refused(monkeypatch, tmp_path, capsys):
    runs = series()
    runs[0]["trace"]["searches"][0]["failed"] = PRIVATE
    code, out, err = run_main(monkeypatch, tmp_path, capsys, runs)
    assert code == 2 and not out and PRIVATE not in err


def test_series_needs_three_runs():
    with pytest.raises(ValueError):
        joint_series.summarize(series()[:2])
