"""Protect the published title-only ablation against incomplete judgments."""

import json

import pytest

from evals.title_relevance import POOL, evaluate, score


def test_replay_all_judgments() -> None:
    data = json.loads(POOL.read_text("utf-8"))
    report = evaluate(data)
    assert report["questions"] == 26
    assert report["judged_pairs"] == 321
    assert report["unanimous"] == 307
    assert report["semantic"]["questions_with_direct_hit"] == 20
    assert report["semantic"]["direct@5"] == pytest.approx(45 / 130)
    assert report["semantic"]["related_or_direct@5"] == pytest.approx(88 / 130)
    assert report["semantic"]["nDCG@5"] == pytest.approx(0.600954616)
    data["cases"][0]["candidates"].popitem()
    with pytest.raises(ValueError, match="Candidate pool"):
        evaluate(data)


def test_scoring_rejects_ranking_drift_and_penalizes_short_lists() -> None:
    grades = {"x": 1, "y": 2, "z": 0}
    assert score(grades, ["y", "x"])["nDCG@5"] == 1
    assert score(grades, ["y", "x"])["direct@5"] == pytest.approx(0.2)
    assert score(grades, ["x", "y"])["nDCG@5"] < 1
    with pytest.raises(ValueError, match="distinct"):
        score(grades, ["y", "y"])
    with pytest.raises(ValueError, match="Unjudged"):
        score(grades, ["unknown"])
