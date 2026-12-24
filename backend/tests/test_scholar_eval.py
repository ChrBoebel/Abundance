import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from abundance_research import scholar_eval, scholar_eval_full
from abundance_research.scholar import Scholar
from abundance_research.scholar_eval_full import (
    Pair,
    Query,
    Result,
    interval,
    retrieve,
    select,
    summary,
)
from abundance_research.scholar_index import build, generation


def paper(key, title, year=2019, field="Physics"):
    return {
        "id": key,
        "title": title,
        "field": field,
        "year": year,
        "citations": 0,
        "openAccess": None,
        "doi": "",
        "venue": "",
        "keywords": [],
        "authors": [],
        "references": [],
    }


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / "works.jsonl"
    title = "Effects of snow melting and early cloud formation in Zürich"
    records = [
        paper(f"W{i + 15 * j}", title, year)
        for j, year in enumerate((2019, 2020, 2024))
        for i in range(1, 16)
    ]
    records.extend(
        [
            paper("W2626778328", title),  # sample target
            paper("W46", "Rain rain rain with the cloud and sky air ice 2024"),
            paper("W47", title, 1799),
        ]
    )
    path.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    return path


def test_disjoint_balanced_splits_stable_under_reordering(corpus):
    index = Scholar(build(corpus, generation(corpus)))
    dev, count = select(index, "dev")
    test, _ = select(index, "test")
    assert count == 45
    assert {q.target for q in dev + test} == {f"W{i}" for i in range(1, 46)}
    assert Counter(q.period for q in dev) == {
        "1800-2019": 5,
        "2020-2023": 5,
        "2024-2026": 5,
    }
    assert Counter(q.period for q in test) == {
        "1800-2019": 10,
        "2020-2023": 10,
        "2024-2026": 10,
    }
    assert (dev[0].target, dev[0].query) == ("W5", "effects early cloud")
    assert (test[0].target, test[0].query) == ("W4", "snow early formation")
    lines = corpus.read_text().splitlines()
    reordered = corpus.with_name("reordered.jsonl")
    reordered.write_text("\n".join(reversed(lines)))
    assert select(Scholar(build(reordered, generation(reordered))), "test") == (
        test,
        count,
    )


def test_underfilled_stratum_is_not_silently_dropped(corpus):
    corpus.write_text("\n".join(corpus.read_text().splitlines()[1:]))
    with pytest.raises(ValueError, match="15 eligible works in Physics, 1800-2019"):
        select(Scholar(build(corpus, generation(corpus))), "test")


def test_paired_metrics_and_bootstrap_preserve_strata():
    first = Result(1, "W1", "title")
    second = Result(2, "W2", "title")
    last = Result(10, "W2", "title")
    miss = Result(None, None, None)
    pairs = [
        Pair(Query("W1", "", "Science", "2024-2026", ""), second, first),
        Pair(Query("W1", "", "Arts", "2024-2026", ""), last, miss),
        Pair(Query("W1", "", "Arts", "2020-2023", ""), miss, miss),
    ]
    report = summary(pairs)
    assert report["hybrid_wins"] == report["lexical_wins"] == report["ties"] == 1
    assert report["lexical"] == pytest.approx(
        {"Hit@1": 0, "Hit@5": 1 / 3, "MRR@10": 0.2}
    )
    assert report["hybrid"] == pytest.approx(
        {"Hit@1": 1 / 3, "Hit@5": 1 / 3, "MRR@10": 1 / 3}
    )
    assert report["hybrid_minus_lexical_MRR@10"] == pytest.approx(0.4 / 3)
    # One observation in each stratum makes every stratified resample identical.
    assert interval(pairs) == pytest.approx([0.4 / 3, 0.4 / 3])


def test_retrieve_uses_only_query_text(monkeypatch, corpus):
    index = Scholar(build(corpus, generation(corpus)))

    def search(*, q, method, limit):
        assert (q, limit) == ("snow early formation", 10)
        hits = [{"id": "W3", "title": "Snow"}, {"id": "W4", "title": "Ice"}]
        return {"items": hits if method == "lexical" else []}

    monkeypatch.setattr(index, "search", search)
    case = Query("W4", "Ice", "Geology", "2020-2023", "snow early formation")
    assert retrieve(index, case, "lexical") == Result(2, "W3", "Snow")
    assert retrieve(index, case, "hybrid") == Result(None, None, None)


def test_full_cli_outputs_auditable_pairs_and_fingerprint(corpus, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["eval", "--corpus", str(corpus), "--details"])
    scholar_eval_full.main()
    output = json.loads(capsys.readouterr().out)
    assert output["sha256"] == hashlib.sha256(corpus.read_bytes()).hexdigest()
    assert output["size"] == 48
    assert output["eligible"] == 45
    assert output["split"] == "test"
    assert output["queries"] == output["fields"]["Physics"]["queries"] == 30
    assert output["details"][0]["case"]["target"] == "W4"
    assert output["details"][0]["lexical"]["first_id"]


def test_full_cli_never_falls_back_to_sample(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/sample.jsonl").touch()
    monkeypatch.setattr(sys, "argv", ["eval"])
    with pytest.raises(SystemExit) as exc:
        scholar_eval_full.main()
    assert exc.value.code == 2
    assert "Missing corpus data/works.jsonl" in capsys.readouterr().err


def test_ablation_preserves_fallback_and_removes_only_neighbors(corpus):
    directory = build(corpus, generation(corpus))
    control = scholar_eval_full._NoNeighbors(directory)
    assert control.similarities("zzzz") is None
    scores = Scholar(directory).vectors.similarities("snow")
    assert scores is not None and np.max(scores) > 0.65
    assert np.all(control.similarities("snow") == 0)
    output = scholar_eval_full.evaluate(corpus, "dev", True, "no_neighbors")
    assert "lexical" not in output
    assert "no_neighbors" in output["details"][0]
    assert "hybrid_minus_no_neighbors_MRR@10_95pct" in output


def test_sample_cli_stays_on_bundled_corpus(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    sample = Path(__file__).resolve().parents[1] / "data/sample.jsonl"
    (tmp_path / "data/sample.jsonl").write_bytes(sample.read_bytes())
    (tmp_path / "data/works.jsonl").touch()
    monkeypatch.setattr(sys, "argv", ["eval"])
    scholar_eval.main()
    output = json.loads(capsys.readouterr().out)
    assert (output["size"], output["queries"]) == (1008, 10)
    assert output["lexical"]["Recall@5"] == pytest.approx(0.885)
    assert "nDCG@5" in output["hybrid"]


def test_fixed_judgments_require_all_ids(corpus, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["eval", "--corpus", str(corpus)])
    with pytest.raises(ValueError, match="Unknown evaluation targets"):
        scholar_eval.main()


def test_german_questions_cover_every_sample_field_once():
    root = Path(__file__).resolve().parents[1]
    with (root / "data/sample.jsonl").open(encoding="utf-8") as source:
        fields = {p["id"]: p["field"] for p in map(json.loads, source)}
    cases = json.loads((root / "evals/scholar_de.json").read_text(encoding="utf-8"))
    assert len({c["query"] for c in cases}) == len(cases) == 26
    represented = []
    for case in cases:
        assert case["query"].strip().endswith("?")
        targets = case["targets"]
        assert 1 <= len(set(targets)) == len(targets) <= 3
        (field,) = {fields[key] for key in targets}
        represented.append(field)
    assert sorted(represented) == sorted(set(fields.values()))


def test_hybrid_rewards_complete_title_coverage_despite_vector_distractor(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / "works.jsonl"
    records = [
        paper("W1", "Evidence on investor confidence and its role in growth"),
        paper("W2", "Role of evidence in medicine"),
    ]
    path.write_text("\n".join(map(json.dumps, records)))
    index = Scholar(build(path, generation(path)))
    monkeypatch.setattr(index.vectors, "similarities", lambda _: np.array([0.1, 0.9]))
    assert index.search("role investor evidence")["items"] == records


def test_quoted_title_comparison_on_bundled_catalog(tmp_path, monkeypatch):
    from evals.quoted_titles import evaluate

    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    path = Path(__file__).resolve().parents[1] / "data/catalog.jsonl.xz"
    report = evaluate(path)
    assert report["works"] == 26000
    for name, count in (("sample", 53), ("transfer", 245)):
        row = report[name]
        assert row["questions"] == row["promoted_title_at_1"] == count
        assert row["promoted_id_at_1"] > row["bm25_id_at_1"]
        assert row["promoted_id_at_6"] >= row["bm25_id_at_6"]
