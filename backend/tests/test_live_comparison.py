"""Test the live comparison driver without credentials, network or model calls."""

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from abundance_research import bootstrap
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
from tests.joint_run import joint_result, unchecked_result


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
    test_client = MagicMock()
    monkeypatch.setattr(runner, "TestClient", test_client)
    monkeypatch.setattr(runner, "catalog_size", lambda _: 1000)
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
        token = settings.internal_api_token.get_secret_value()
        headers = test_client.call_args.kwargs["headers"]
        assert headers == {"Authorization": f"Bearer {token}"}
        written = [path.read_text() for path in runner.OUTPUT.iterdir()]
        files = sorted(path.name for path in runner.OUTPUT.iterdir())
        out = capsys.readouterr().out
        assert not any(token in text for text in (out, *written))
        return code, settings, files, out

    return start


def with_vectors(result, version):
    artifact = {"kind": "model", "name": "local-corpus-vectors", "version": version}
    return {**result, "metrics": {"manifest": {"artifacts": [artifact]}}}


def test_web_defaults_keep_settings_file_names_and_output(run):
    code, settings, files, out = run()
    assert code == 0
    assert (settings.retrieval_mode, settings.claim_verification_mode) == ("web", "off")
    assert files == sorted(f"live-{name}.json" for name in (MODEL, "gemini-3.8-flash"))
    assert "provenance" not in out and "scope" not in out


def test_web_repeats_refused_calls_unless_told_otherwise(run):
    _, settings, _, out = run("--models", MODEL)
    assert settings.provider_max_retries == 2
    assert "provider_max_retries" not in out
    _, settings, files, out = run("--models", MODEL, "--no-retries", "--case", "class-size")
    assert settings.provider_max_retries == 0
    assert json.loads(out.splitlines()[-1])["setup"] == {
        "retrieval_mode": "web",
        "claim_verification_mode": "off",
        "provider_max_retries": 0,
    }
    assert f"live-class-size-{MODEL}.json" in files


@pytest.mark.parametrize("mode", ["local", "hybrid"])
def test_local_modes_ignore_the_environment_and_disable_retries(run, local_result, mode):
    code, settings, files, out = run(
        "--retrieval-mode",
        mode,
        "--embeddings",
        "openrouter",
        "--models",
        MODEL,
        result=local_result,
    )
    assert code == (mode == "hybrid")  # This old report has no search tracks.
    assert (settings.retrieval_mode, settings.rag_embeddings) == (mode, "openrouter")
    assert settings.rag_corpus is None
    assert settings.provider_max_retries == 0
    assert json.loads(out.splitlines()[-1])["setup"] == {
        "retrieval_mode": mode,
        "claim_verification_mode": "off",
        "embeddings": "openrouter",
        "scope": {"catalog": 1000, "notes": 16, "abstracts": 0},
    }
    assert files == [f"live-{mode}-openrouter-coding-assistants-{MODEL}.json"]
    assert json.loads(out.splitlines()[-1])["provenance"] == {
        "with_passage": 1,
        "with_passage_cited": 1,
        "without_passage": 1,
        "without_passage_cited": 0,
        "linked": 1,
        "vectors": "lexical-only",
        "corpus_vectors": None,
    }
    assert "Private" not in out and "http" not in out and "note-" not in out


@pytest.mark.parametrize(
    "arguments",
    [
        ["--embeddings", "local"],
        ["--require-vectors"],
        ["--corpus", __file__],
        ["--retrieval-mode", "hybrid", "--models", MODEL, "--corpus", "missing.jsonl"],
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
    arguments = ("--retrieval-mode", "local", "--embeddings", embeddings, "--models", MODEL)
    assert run(*arguments, "--require-vectors", result=result)[0] == code


def test_required_vectors_need_a_cited_passage(run, local_result):
    result = with_vectors(local_result, VERSION)
    result["report"]["claims"][0]["evidence_ids"] = ["web"]
    arguments = ("--retrieval-mode", "local", "--models", MODEL)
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


def joint_stream(result, **changes):
    """Replay a joint result as the events that the server would send."""
    lines = []
    for number, row in enumerate(result["trace"]["searches"]):
        shared = {"unit_id": f"unit-{number}", "origin": row["origin"], "round": row["round"]}
        lines += [
            event("evidence.search.started", **shared, query=row["query"], relation=row["relation"]),
            event(
                "evidence.search.completed",
                **shared,
                hit_count=row["hits"],
                lead_count=row["leads"],
            ),
        ]
    completed = {key: result[key] for key in ("report", "evaluation", "claim_checks")} | changes
    return [
        *lines,
        event("evidence.opening.completed", round=1, lead_count=4, opened_count=1),
        event("review.completed", round=1, gap_count=1, follow_up_count=0),
        event("report.completed", **completed),
        event("run.metrics", metrics=result["metrics"]),
        event("run.completed"),
    ]


def test_joint_stream_keeps_the_evidence_trail_without_internal_ids():
    expected = joint_result()
    expected["claim_checks"][0]["quote"] = "PRIVATE QUOTE"
    result = runner.score_stream(joint_stream(expected), runner.HYBRID_WORK)
    assert result["trace"] == expected["trace"]
    assert "unit-" not in json.dumps(result) and "PRIVATE QUOTE" not in json.dumps(result)
    assert "private_quotes_exposed" not in result["failed_checks"]


@pytest.mark.parametrize(
    "review, expected",
    [
        ({"gap_count": 0, "gap_review_failed": False}, {"gaps": 0, "gapReviewFailed": False}),
        ({"gap_review_failed": True}, {"gapReviewFailed": True}),
        ({}, {}),
        # Older servers only send the count.
        ({"gap_count": 0}, {"gaps": 0}),
    ],
)
def test_gap_review_keeps_missing_numbers_missing(review, expected):
    lines = joint_stream(joint_result())
    [index] = [number for number, line in enumerate(lines) if "review.completed" in line]
    lines[index] = event("review.completed", round=1, follow_up_count=0, **review)
    [row] = runner.score_stream(lines, runner.HYBRID_WORK)["trace"]["rounds"]
    assert row == {"round": 1, "leads": 4, "opened": 1, "followUps": 0, **expected}


def test_synthesis_keeps_only_the_agreed_counts():
    def synthesis(**data):
        lines = [event("synthesis.started", **data), *joint_stream(joint_result())]
        return runner.score_stream(lines, runner.HYBRID_WORK)["trace"].get("synthesis")

    row = dict.fromkeys(runner.COVERAGE, 1)
    counts = {
        **dict.fromkeys(runner.SYNTHESIS, 0),
        "dropped_findings": {"invalid_range": 1},
        "coverage": [row, row | {"facet": 2, "own_results": 0}],
    }
    assert synthesis(**counts, run_id="PRIVATE") == counts
    assert synthesis(weakened_finding_count=2) == {"weakened_finding_count": 2}
    assert synthesis(coverage=[{**row, "question": "PRIVATE"}]) == {"coverage": [row]}
    reading = {"open_points": 2, "added": 1, "replaced": 0, "failed": 0}
    assert synthesis(second_reading=reading | {"note": "PRIVATE"}) == {"second_reading": reading}
    # A failed reading reports no findings, and zeros must not stand in for them.
    failed = {"open_points": 2, "failed": 1}
    assert synthesis(second_reading=failed) == {"second_reading": failed}
    assert synthesis(second_reading={}) is synthesis(second_reading={"open_points": 2}) is None
    # Older servers only send the number of findings, or nothing.
    assert synthesis(finding_count=3) == {"finding_count": 3}
    assert synthesis() is None
    for damaged in ("PRIVATE", None, True, -1, 1.5):
        assert synthesis(finding_count=damaged, coverage=damaged, dropped_findings=damaged) is None
        assert synthesis(weakened_finding_count=damaged) is None
        assert synthesis(coverage=[row, row | {"limits": damaged}]) is None
        assert synthesis(dropped_findings={"over_limit": damaged}) is None
        for key in runner.SECOND_READING:
            assert synthesis(second_reading=reading | {key: damaged}) is None
    # Leaving out an unknown reason would understate the total.
    assert synthesis(dropped_findings={"over_limit": 1, "PRIVATE": 1}) is None


def test_unanswered_search_counts_as_failed():
    lines = joint_stream(joint_result())
    del lines[1]
    trace = runner.score_stream(lines, runner.HYBRID_WORK)["trace"]
    assert [row["failed"] for row in trace["searches"]] == [True, False, False]


def test_private_quotes_from_a_faulty_server_fail_and_are_not_stored():
    source = joint_result()
    source["report"]["claims"][0]["quotes"] = {"e": "PRIVATE QUOTE"}
    source["report"]["claims"][2]["counter_evidence"][0]["quotes"] = {"e": "PRIVATE QUOTE"}
    result = runner.score_stream(joint_stream(source), runner.HYBRID_WORK)
    assert "private_quotes_exposed" in result["failed_checks"]
    assert "PRIVATE QUOTE" not in json.dumps(result)


def _uncheck(result):
    result["evaluation"]["claim_verification"]["verified_pair_count"] = 3


def _repeat_work(result):
    first, second = result["report"]["evidence"][:2]
    second["url"] = first["url"].replace("abs", "pdf")


def _leave_unused(result):
    for item in result["report"]["evidence"][:2]:
        item["used"] = False


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda _: None, []),
        (_uncheck, ["too_few_checked_pairs"]),
        (_repeat_work, ["too_few_supporting_works", "duplicate_work"]),
        (_leave_unused, ["too_few_used_works"]),
        (
            lambda item: item["claim_checks"][0].update(has_exact_quote=False),
            ["unbound_confirmed_claim", "too_few_supporting_works"],
        ),
        (
            lambda item: item["report"]["claims"][0].update(verdict="insufficient"),
            ["too_few_confirmed_claims", "too_few_supporting_works"],
        ),
        (
            lambda item: item.pop("claim_checks"),
            ["missing_claim_checks", "unbound_confirmed_claim", "too_few_supporting_works"],
        ),
    ],
)
def test_joint_acceptance_criteria(change, expected):
    result = joint_result()
    change(result)
    assert runner.acceptance_failures(result) == expected


def test_run_without_verification_must_mark_every_claim():
    result = unchecked_result()
    assert runner.acceptance_failures(result) == []
    result["report"]["claims"][1]["verdict"] = "supports"
    assert runner.acceptance_failures(result) == ["unchecked_claim_not_marked"]


@pytest.mark.parametrize("verdict", ["supports", "contradicts", None])
def test_objection_without_verification_must_be_marked(verdict):
    result = unchecked_result()
    objection = result["report"]["claims"][2]["counter_evidence"][0]
    assert objection["verdict"] == "not_checked" and runner.all_unchecked(result)
    objection["verdict"] = verdict
    assert runner.acceptance_failures(result) == ["unchecked_claim_not_marked"]
    del objection["verdict"]
    assert not runner.all_unchecked(result)


def test_joint_run_needs_every_track_and_an_opened_original():
    result = joint_result()
    assert runner.track_failures(result, strict=True) == []
    result["report"]["tracks"][0]["status"] = "unavailable"
    result["trace"]["rounds"][0]["opened"] = 0
    assert runner.track_failures(result, strict=False) == ["no_opened_original"]
    assert runner.track_failures(result, strict=True) == [
        "no_opened_original", "unavailable_track",
    ]  # fmt: skip
    assert "missing_track" in runner.track_failures({"report": {}}, strict=False)


@pytest.fixture
def corpus(tmp_path):
    path = tmp_path / "abstracts.jsonl"
    row = json.loads(runner.SAMPLE.read_text("utf-8").splitlines()[0])
    rows = [
        {**row, "id": "a", "license": "cc-by"},
        {**row, "id": "b", "license": "unknown"},
        {**row, "id": "c", "license": "cc-by", "text": row["title"]},
    ]
    path.write_text("\n".join(map(json.dumps, rows)))
    return path


def test_real_corpus_run_checks_both_encoders_and_records_the_sizes(run, corpus):
    arguments = (
        *("--retrieval-mode", "hybrid", "--embeddings", "openrouter", "--models", MODEL),
        *("--case", "hybrid-work", "--corpus", str(corpus), "--require-vectors"),
        "--verify-claims",
    )
    code, settings, files, out = run(*arguments, result=joint_result())
    assert (code, settings.rag_corpus) == (0, corpus)
    assert settings.claim_verification_mode == "on"
    summary = json.loads(out.splitlines()[-1])
    assert summary["setup"]["scope"] == {"catalog": 1000, "abstracts": 2, "notes": 16}
    assert summary["web_usage"]["credits"] == 2.5
    assert str(corpus) not in out

    # A second paid run keeps the first result.
    result = joint_result()
    result["metrics"]["manifest"]["artifacts"].pop()
    code, _, files, _ = run(*arguments, result=result)
    assert code == 1
    assert len(files) == 2


def test_missing_catalog_stops_before_a_paid_call(run, monkeypatch):
    monkeypatch.setattr(runner, "catalog_size", lambda _: 0)
    arguments = ("--retrieval-mode", "hybrid", "--models", MODEL)
    with pytest.raises(SystemExit):
        run(*arguments, "--require-vectors", result=joint_result())
    assert not list(runner.OUTPUT.iterdir())


def test_available_vectors_must_match_every_corpus(monkeypatch, corpus):
    versions = [REMOTE, VERSION]
    agent = SimpleNamespace(vector_versions=lambda: versions)
    monkeypatch.setattr(bootstrap, "build_passages", lambda *_: agent)
    settings = runner.AbundanceSettings(rag_corpus=corpus, rag_embeddings="openrouter")
    assert runner.vectors_available(settings)
    versions[1] = None
    assert not runner.vectors_available(settings)


@pytest.mark.parametrize("status, size", [(200, 7), (503, 0)])
def test_catalog_size_comes_from_the_running_server(status, size):
    client = Mock()
    client.get.return_value.status_code = status
    client.get.return_value.json.return_value = {"size": 7}
    assert runner.catalog_size(client) == size
