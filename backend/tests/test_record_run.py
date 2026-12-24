"""Test the public export of a live run without network or provider calls."""

import json
import sys

import pytest

from abundance_research.adapters import ModelCatalog
from evals import record_run as recorder
from tests.joint_run import PRIVATE, joint_result, unchecked_result


def test_export_links_claims_to_sources_without_private_data():
    result = joint_result()
    result["report"]["claims"][0]["quotes"] = {"x": PRIVATE}
    result["report"]["claims"][2]["counter_evidence"][0]["quotes"] = {"x": PRIVATE}
    result["report"]["evidence"][0]["excerpt"] = PRIVATE
    result["claim_checks"][0]["quote"] = PRIVATE
    result["trace"]["searches"][0]["query"] = PRIVATE
    trace = recorder.record(result)
    text = json.dumps(trace)
    assert trace["searches"] and all("query" not in row for row in trace["searches"])
    assert PRIVATE not in text and '"quote' not in text and "Statement" not in text
    assert [item["id"] for item in trace["sources"]] == ["S1", "S2", "S3", "S4"]
    assert trace["sources"][0]["origins"] == ["passages", "catalog"]
    assert trace["sources"][0]["passage"]["document_id"] == "note-peng-2023"
    assert trace["claims"][1]["pairs"] == [
        {"source": "S2", "verdict": "supports", "bound": True},
        {"source": "S4", "verdict": "insufficient", "bound": True},
    ]
    assert trace["claims"][2]["counter"] == ["S2"]
    assert trace["claims"][2]["counterVerdicts"] == {"S2": "supports"}
    assert "counterVerdicts" not in trace["claims"][0]
    assert [item["cited"] for item in trace["sources"]] == [True] * 4
    assert [item["secondary"] for item in trace["sources"]] == [False, False, False, True]
    assert trace["tracks"][0]["cited_count"] == 2
    assert trace["sourceUse"] == {"used": 3, "minimum": 0.5}
    assert trace["question"] == recorder.CASES["hybrid-work"].inquiry


def test_older_reports_leave_the_new_fields_unknown():
    result = joint_result()
    for item in result["report"]["evidence"]:
        del item["cited"], item["secondary"]
    for row in result["report"]["tracks"]:
        row["cited_count"] = None
    del result["report"]["claims"][2]["counter_evidence"][0]["verdict"]
    trace = recorder.record(result)
    assert trace["claims"][2]["counter"] == ["S2"]
    text = json.dumps(trace)
    assert not any(name in text for name in ("cited", "secondary", "counterVerdicts"))


def with_gap_review(outcome):
    """Return an older run, which always counted gaps, with this review outcome."""
    result = joint_result()
    operations = result["metrics"]["operations"]
    operations.append(operations[0] | {"operation": "evidence.gaps", "outcome": outcome})
    rounds = result["trace"]["rounds"]
    rounds[0]["gaps"] = 0
    rounds.append(rounds[0] | {"round": 2})
    return result


def test_found_and_evaluated_works_stay_separate():
    result = joint_result()
    for item in result["report"]["evidence"]:
        item["read"] = item["used"]
    result["report"]["tracks"][0] |= {"opened_count": 4, "read_count": 3}
    trace = recorder.record(result)
    assert [item["read"] for item in trace["sources"]] == [True, True, True, False]
    assert (trace["tracks"][0]["opened_count"], trace["tracks"][0]["read_count"]) == (4, 3)
    assert "read_count" not in trace["tracks"][1]


@pytest.mark.parametrize("outcome, failed", [("failed", True), ("succeeded", False)])
def test_failed_gap_review_differs_from_one_without_gaps(outcome, failed):
    first, second = recorder.record(with_gap_review(outcome))["rounds"]
    assert first["gapReviewFailed"] is failed
    assert first.get("gaps") == (None if failed else 0)
    # The second round has no gap review, so its zero proves nothing.
    assert not {"gaps", "gapReviewFailed"} & second.keys()
    [older] = recorder.record(joint_result())["rounds"]
    assert older["gaps"] == 1 and "gapReviewFailed" not in older


@pytest.mark.parametrize(
    "review", [{"gaps": 0, "gapReviewFailed": False}, {"gapReviewFailed": True}, {}]
)
def test_gap_review_is_published_as_the_server_reported_it(review):
    result = joint_result()
    counts = {"round": 1, "leads": 4, "opened": 1, "followUps": 0}
    result["trace"]["rounds"] = [{**counts, **review}]
    result["trace"]["synthesis"] = {"coverage": [{"facet": 1, "findings": 2}]}
    trace = recorder.record(result)
    assert trace["rounds"] == [{**counts, **review}]
    assert "synthesis" not in trace and "facet" not in json.dumps(trace)


@pytest.mark.parametrize("value", [PRIVATE, [PRIVATE], {PRIVATE: 1}, 1.5, -1, 9])
@pytest.mark.parametrize("field", ["read", "cited", "secondary", "read_count", "cited_count"])
def test_optional_fields_never_carry_unchecked_content(field, value):
    if (field, value) == ("cited_count", 9):
        return  # A plausible count.
    result = joint_result()
    row = result["report"]["tracks" if field.endswith("_count") else "evidence"][0]
    row[field] = value
    with pytest.raises(ValueError) as exc:
        recorder.record(result)
    assert PRIVATE not in str(exc.value)


def test_source_of_an_unchecked_objection_is_never_reported_as_checked():
    result = joint_result()
    objections = result["report"]["claims"][2]["counter_evidence"]
    objections[:0] = [{**objections[0], "verdict": "not_checked"}]
    assert recorder.record(result)["claims"][2]["counterVerdicts"] == {"S2": "not_checked"}
    objections[0]["verdict"] = "contradicts"
    with pytest.raises(ValueError):
        recorder.record(result)


def test_export_keeps_cost_credits_models_and_sizes():
    trace = recorder.record(joint_result())
    assert trace["metrics"]["usage"]["cost_usd"] == 0.02
    assert trace["metrics"]["web_usage"]["credits"] == 2.5
    assert trace["metrics"]["web_usage"]["unreported_calls"] == 1
    assert [item["start_ms"] for item in trace["metrics"]["operations"]] == [
        500, 1500, 2500, 3500, 4500,
    ]  # fmt: skip
    assert [item["name"] for item in trace["models"]] == [
        "DeepSeek V4.1 Flash 1214",
        "DeepSeek V4 Flash 0731",
    ]
    assert trace["scope"] == {"catalog": 1000, "abstracts": 500, "notes": 16}
    assert trace["encoders"] == {
        "abstracts": "Multilingual E5 Small (lokal)",
        "notes": "Multilingual E5 Large (OpenRouter)",
    }


def test_second_reading_is_published_as_a_timed_step_only():
    result = joint_result()
    operations = result["metrics"]["operations"]
    operations.append(operations[0] | {"operation": "evidence.reread"})
    result["trace"]["synthesis"] = {"second_reading": {"open_points": 2, "failed": 0}}
    trace = recorder.record(result)
    assert trace["metrics"]["operations"][-1] == {
        "operation": "evidence.reread", "start_ms": 500, "duration_ms": 900, "outcome": "succeeded",
    }  # fmt: skip
    assert "second_reading" not in json.dumps(trace) and "open_points" not in json.dumps(trace)
    assert len(trace["sources"]) == 4


def test_missing_prices_and_web_usage_stay_unknown():
    result = joint_result()
    result["metrics"]["usage"] |= {"priced_calls": 8, "cost_usd": None}
    result["metrics"]["web_usage"] = None
    metrics = recorder.record(result)["metrics"]
    assert (metrics["usage"]["priced_calls"], metrics["usage"]["cost_usd"]) == (8, None)
    assert "web_usage" not in metrics


def test_unanswered_pair_is_named_and_sentences_need_an_option():
    result = joint_result()
    del result["claim_checks"][2]
    result["evaluation"]["claim_verification"] |= {"status": "partial", "verified_pair_count": 3}
    trace = recorder.record(result, statements=True)
    assert trace["claims"][1]["statement"] == "Statement 2"
    assert trace["claims"][1]["pairs"][1] == {
        "source": "S4", "verdict": "not_checked", "bound": False,
    }  # fmt: skip


def test_run_without_verification_marks_every_claim_and_pair(monkeypatch, tmp_path, capsys):
    trace = recorder.record(unchecked_result())
    assert trace["evaluation"]["claim_verification"]["status"] == "disabled"
    assert {claim["verdict"] for claim in trace["claims"]} == {"not_checked"}
    pairs = [pair for claim in trace["claims"] for pair in claim["pairs"]]
    assert all((pair["verdict"], pair["bound"]) == ("not_checked", False) for pair in pairs)
    assert trace["sourceUse"]["used"] == 0
    assert trace["claims"][2]["counterVerdicts"] == {"S2": "not_checked"}
    path = tmp_path / "result.json"
    path.write_text(json.dumps(unchecked_result()))
    monkeypatch.setattr(sys, "argv", ["record", str(path)])
    assert recorder.main() == 0
    assert "verification was off" in capsys.readouterr().err


@pytest.mark.parametrize("verdict", ["supports", "insufficient", None])
@pytest.mark.parametrize("objection", [False, True])
def test_run_without_verification_may_not_show_a_verdict(verdict, objection):
    result = unchecked_result()
    claim = result["report"]["claims"][2]
    (claim["counter_evidence"][0] if objection else claim)["verdict"] = verdict
    with pytest.raises(ValueError):
        recorder.record(result)


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://a.org/x?page=2#part", "https://a.org/x?page=2"),
        ("https://user:pw@a.org:8443/x", "https://a.org:8443/x"),
        ("https://a.org/x?page=2&api_key=1", "https://a.org/x"),
        ("https://a.org/x?X-Amz-Signature=1", "https://a.org/x"),
        ("https://a.org/x?sig=", "https://a.org/x"),
    ],
)
def test_links_carry_no_access_data(url, expected):
    assert recorder.public_url(url) == expected


def test_links_must_be_public():
    with pytest.raises(ValueError):
        recorder.public_url("file:///home/x")


@pytest.mark.parametrize(
    "change",
    [
        lambda item: item.update(error="failed"),
        lambda item: item.update(case="other"),
        lambda item: item.pop("claim_checks"),
        lambda item: item.pop("trace"),
        lambda item: item["claim_checks"][0].update(verdict="insufficient"),
        lambda item: item["claim_checks"][0].update(has_exact_quote=False),
        lambda item: item["report"]["evidence"][0]["passage"].update(end=9000),
        lambda item: item["trace"]["rounds"][0].update(gapReviewFailed=True),
        lambda item: item["trace"]["rounds"][0].update(gapReviewFailed=PRIVATE),
        lambda item: item["trace"]["rounds"][0].update(gaps=None, gapReviewFailed=False),
        lambda item: item["metrics"]["operations"][0].update(
            operation="evidence.gaps", outcome="failed"
        ),
    ],
)
def test_unproven_results_are_refused(change):
    result = joint_result()
    change(result)
    with pytest.raises(ValueError):
        recorder.record(result)


def test_every_selectable_model_has_a_readable_name():
    assert recorder.MODEL_NAMES.keys() == set(ModelCatalog.aliases())


def test_command_prints_json_and_warns_about_failed_checks(monkeypatch, tmp_path, capsys):
    path = tmp_path / "result.json"
    path.write_text(json.dumps({**joint_result(), "failed_checks": ["duplicate_work"]}))
    monkeypatch.setattr(sys, "argv", ["record", str(path)])
    assert recorder.main() == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["claims"]
    assert "duplicate_work" in output.err

    path.write_text(PRIVATE)
    with pytest.raises(SystemExit):
        recorder.main()
    assert PRIVATE not in capsys.readouterr().err
