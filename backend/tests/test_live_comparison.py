"""Test the live comparison driver without credentials, network or model calls."""

import json
from unittest.mock import Mock

import pytest

from evals import live_comparison as runner


def event(name, **data):
    return "data: " + json.dumps({"type": name, "data": data})


def test_live_calls_require_an_explicit_opt_in(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["compare", "--case", "hybrid-work"])
    monkeypatch.setattr(runner, "collect", lambda *_: pytest.fail("live request"))
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    assert "Pass --live" in capsys.readouterr().err


def test_collect_sends_the_selected_case_and_counts_errors_only():
    client = Mock()
    client.post.return_value.status_code = 200
    client.post.return_value.iter_lines.return_value = [
        ": heartbeat",
        "id: 1",
        event("evidence.search.started", query="private search"),
        event("evidence.search.failed", message="upstream internal detail"),
        event("run.failed", code="no_evidence"),
    ]
    result = runner.collect(client, "deepseek", runner.HYBRID_WORK)
    assert client.post.call_args.kwargs["json"] == {
        "inquiry": runner.HYBRID_WORK.inquiry,
        "mode": "quick",
        "model": "deepseek",
    }
    assert result == {
        "case": "hybrid-work",
        "searches": 1,
        "search_failures": 1,
        "error": "no_evidence",
    }


def test_requires_metrics_and_a_report_before_scoring():
    incomplete = runner.score_stream([event("run.completed")], runner.CASE)
    assert incomplete["error"] == "incomplete_stream"
    assert incomplete["case"] == "coding-assistants"
    client = Mock()
    client.post.return_value.status_code = 503
    assert runner.collect(client, "deepseek") == {"error": "http_503"}


def test_stream_focus_uses_answer_text_only():
    def failed_checks(summary, statement):
        report = {
            "markdown": "## Quellen\nPeng METR Copilot 2025",
            "summary": summary,
            "claims": [{"statement": statement}],
        }
        lines = [
            event("report.completed", report=report, evaluation={}),
            event("run.metrics", metrics={}),
            event("run.completed"),
        ]
        return runner.score_stream(lines, runner.CASE)["failed_checks"]

    assert "insufficient_topic_focus" in failed_checks("Summary", "No findings.")
    assert "insufficient_topic_focus" not in failed_checks("Peng", "METR")
