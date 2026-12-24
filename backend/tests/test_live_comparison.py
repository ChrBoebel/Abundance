"""Test the live comparison driver without credentials, network or model calls."""

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.adapters.openrouter_embeddings import SPACE
from abundance_research.adapters.passage_vectors import VERSION
from abundance_research.application.rendering import public_report_payload
from abundance_research.domain import (
    Claim,
    EvidenceRecord,
    ResearchReport,
    ResearchUnit,
)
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


MODEL = runner.ModelCatalog.DEFAULT_ALIAS
REMOTE = SPACE.version


@pytest.mark.parametrize(
    ("status", "pairs", "expected"),
    [
        ("unavailable", 0, ["incomplete_claim_verification"]),
        ("partial", 2, ["incomplete_claim_verification"]),
        ("complete", 4, ["incomplete_claim_verification"]),
        ("complete", 5, []),
    ],
)
def test_report_with_valid_links_still_requires_full_pair_checks(
    status, pairs, expected
):
    review = {
        "evidence_assessment": {
            "status": "complete",
            "assessed_count": 9,
            "evidence_count": 9,
        },
        "claim_verification": {
            "status": status,
            "verified_pair_count": pairs,
            "pair_count": 5,
            "supported_claim_count": 0,
        },
    }
    assert runner.incomplete_reviews(review) == expected


def test_missing_reviews_are_not_complete():
    assert runner.incomplete_reviews({}) == [
        "incomplete_evidence_assessment",
        "incomplete_claim_verification",
    ]


@pytest.fixture
def local_result(monkeypatch, tmp_path):
    """Build a public report from real bundled passages and one web source."""
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "no-vectors"))
    source = LocalCorpusEvidenceSource(runner.SAMPLE)
    unit = ResearchUnit(
        question="Senken zwei Tage Homeoffice die Fluktuation?", purpose="test"
    )
    (note, *_) = asyncio.run(source.search(unit, max_results=1))
    web = EvidenceRecord(
        id="web", title="Private", url="https://example.org/x", excerpt="Private"
    )
    report = ResearchReport(
        inquiry_id="test",
        title="Private",
        summary="Private",
        claims=[Claim(statement="Private", evidence_ids=[note.id])],
        evidence=[note, web],
    )
    artifacts = [
        item.model_dump(mode="json") for item in source.observability_artifacts("")
    ]
    return {
        "report": public_report_payload(report),
        "metrics": {"manifest": {"artifacts": artifacts}},
        "failed_checks": [],
    }


@pytest.fixture
def run(monkeypatch, tmp_path, capsys):
    """Run the CLI with a fake server, so that no .env file or provider is used."""
    create_app = Mock()
    monkeypatch.setitem(
        sys.modules, "backend_server", SimpleNamespace(create_app=create_app)
    )
    monkeypatch.setattr(runner, "TestClient", MagicMock())
    monkeypatch.setattr(runner, "vectors_available", lambda _: True)
    monkeypatch.setattr(runner.logging, "disable", lambda _: None)
    monkeypatch.setattr(runner, "OUTPUT", tmp_path / "results")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setenv("ABUNDANCE_RAG_CORPUS", "/private/corpus.jsonl")

    def start(*arguments, result=None):
        monkeypatch.setattr(
            runner, "collect", lambda *_: result or {"failed_checks": []}
        )
        monkeypatch.setattr("sys.argv", ["compare", "--live", *arguments])
        code = runner.main()
        settings = create_app.call_args.kwargs["settings"]
        files = sorted(path.name for path in runner.OUTPUT.iterdir())
        return code, settings, files, capsys.readouterr().out

    return start


def with_vectors(result, version):
    artifact = {"kind": "model", "name": "local-corpus-vectors", "version": version}
    return {**result, "metrics": {"manifest": {"artifacts": [artifact]}}}


def test_web_defaults_keep_settings_file_names_and_output(run):
    code, settings, files, out = run()
    assert code == 0
    assert settings == runner.AbundanceSettings(deployment_environment="test")
    assert files == sorted(f"live-{name}.json" for name in (MODEL, "gemini-3.8-flash"))
    assert "provenance" not in out and "retrieval_mode" not in out


@pytest.mark.parametrize("mode", ["local", "hybrid"])
def test_local_modes_pin_the_sample_and_disable_retries(run, local_result, mode):
    code, settings, files, out = run(
        "--retrieval-mode",
        mode,
        "--embeddings",
        "openrouter",
        "--models",
        MODEL,
        result=local_result,
    )
    assert code == 0
    assert (settings.retrieval_mode, settings.rag_embeddings) == (mode, "openrouter")
    assert settings.rag_corpus == runner.SAMPLE
    assert settings.provider_max_retries == settings.verification_schema_retries == 0
    assert files == [f"live-{mode}-openrouter-coding-assistants-{MODEL}.json"]
    assert json.loads(out.splitlines()[-1])["provenance"] == {
        "with_passage": 1,
        "with_passage_cited": 1,
        "without_passage": 1,
        "without_passage_cited": 0,
        "linked": 1,
        "vectors": "lexical-only",
    }
    assert "Private" not in out and "http" not in out and "note-" not in out


@pytest.mark.parametrize(
    "arguments",
    [
        ["--embeddings", "local"],
        ["--require-vectors"],
        ["--retrieval-mode", "local"],
        ["--retrieval-mode", "hybrid", "--models", MODEL, "gemini-3.8-flash"],
    ],
)
def test_invalid_combinations_stop_before_the_server_loads(monkeypatch, arguments):
    monkeypatch.setitem(sys.modules, "backend_server", None)
    monkeypatch.setattr("sys.argv", ["compare", "--live", *arguments])
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "mode, missing, allowed",
    [
        ("local", "TAVILY_API_KEY", True),
        ("local", "OPENROUTER_API_KEY", False),
        ("hybrid", "TAVILY_API_KEY", False),
        ("web", "TAVILY_API_KEY", False),
    ],
)
def test_only_used_providers_need_a_key(run, monkeypatch, mode, missing, allowed):
    monkeypatch.delenv(missing)
    arguments = ("--retrieval-mode", mode, "--models", MODEL)
    if allowed:
        assert run(*arguments)[0] == 0
    else:
        with pytest.raises(SystemExit):
            run(*arguments)


@pytest.mark.parametrize(
    "embeddings, version, code",
    [
        ("local", VERSION, 0),
        ("openrouter", REMOTE, 0),
        ("local", REMOTE, 1),
        ("openrouter", VERSION, 1),
        ("openrouter", "unknown-model-v1", 1),
        ("local", "lexical-only", 1),
    ],
)
def test_required_vectors_reject_fallbacks(
    run, local_result, embeddings, version, code
):
    result = with_vectors(local_result, version)
    arguments = (
        "--retrieval-mode",
        "hybrid",
        "--embeddings",
        embeddings,
        "--models",
        MODEL,
    )
    assert run(*arguments, "--require-vectors", result=result)[0] == code


def test_required_vectors_need_a_cited_passage(run, local_result):
    result = with_vectors(local_result, VERSION)
    result["report"]["claims"][0]["evidence_ids"] = ["web"]
    arguments = ("--retrieval-mode", "hybrid", "--models", MODEL)
    assert run(*arguments, result=result)[0] == 0
    assert run(*arguments, "--require-vectors", result=result)[0] == 1


def test_missing_vector_file_stops_before_a_paid_call(monkeypatch, tmp_path):
    create_app = Mock()
    monkeypatch.setitem(
        sys.modules, "backend_server", SimpleNamespace(create_app=create_app)
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "OUTPUT", tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "compare",
            "--live",
            "--retrieval-mode",
            "local",
            "--models",
            MODEL,
            "--embeddings",
            "openrouter",
            "--require-vectors",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    create_app.assert_not_called()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "field, value", [("end", 99999), ("start", None), ("document_id", "note-x")]
)
def test_wrong_passage_links_fail_the_run(run, local_result, field, value):
    local_result["report"]["evidence"][0]["passage"][field] = value
    code, _, _, out = run(
        "--retrieval-mode", "local", "--models", MODEL, result=local_result
    )
    assert code == 1
    assert json.loads(out.splitlines()[-1])["provenance"]["linked"] == 0
