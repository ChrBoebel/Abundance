"""Verify the citation protocol offline with synthetic titles and labels."""

import json
import math
import os
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from abundance_research.scholar import Scholar
from evals import scidocs


def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, judgments: str) -> Path:
    archive = tmp_path / "scidocs.zip"
    with ZipFile(archive, "w") as source:
        source.writestr(
            "scidocs/corpus.jsonl",
            '{"_id":"b","title":"Cloud Atlas","text":"hidden abstract",'
            '"metadata":{"references":["a"],"authors":["hidden author"]}}\n'
            '{"_id":"a","title":"Water Cycle"}\n',
        )
        source.writestr(
            "scidocs/queries.jsonl",
            '{"_id":"q","text":"Clouds","metadata":{"references":["a","b"]}}\n',
        )
        source.writestr(
            "scidocs/qrels/test.tsv", "query-id\tcorpus-id\tscore\r\n" + judgments
        )
        source.writestr("../unexpected", "do not extract")
    monkeypatch.setattr(scidocs, "SHA256", scidocs.digest(archive))
    return archive


def test_title_only_index(tmp_path, monkeypatch):
    archive = release(tmp_path, monkeypatch, "q\tb\t1\r\nq\ta\t0\r\n")
    data = scidocs.load(archive)
    assert data.queries == {"q": "Clouds"}
    assert data.positives == {"q": {"b"}}
    assert data.judgments == 2
    assert not (tmp_path.parent / "unexpected").exists()
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "preview"))
    directory = scidocs._build_index(data.titles, str(tmp_path))
    assert directory.parent == tmp_path
    assert os.environ["SCHOLAR_CACHE_DIR"] == str(tmp_path / "preview")
    assert not (tmp_path / "preview").exists()
    path = tmp_path / "titles.jsonl"
    papers = [json.loads(row) for row in path.read_text().splitlines()]
    assert [paper["id"] for paper in papers] == ["a", "b"]
    assert all(paper["citations"] == 0 and not paper["references"] for paper in papers)
    index = Scholar(directory)
    assert index.search(q="hidden", method="lexical")["total"] == 0
    assert index.search(q="clouds", method="lexical")["items"][0]["id"] == "b"


def test_reject_unverified_before_parsing(tmp_path):
    path = tmp_path / "bad.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="SHA-256"):
        scidocs.load(path)


@pytest.mark.parametrize(
    "judgments",
    ["q\ta\t0\n", "q\tz\t1\n", "z\ta\t1\n", "q\ta\t2\n", "q\ta\t1\nq\ta\t0\n"],
)
def test_invalid_labels(tmp_path, monkeypatch, judgments):
    with pytest.raises(ValueError):
        scidocs.load(release(tmp_path, monkeypatch, judgments))


def test_full_queries_keep_misses_and_remove_self_before_cutoff():
    long_title = " ".join(f"constellation{i}" for i in range(20))
    papers = ["q", *map(str, range(1, 12))]
    data = scidocs.Dataset(
        titles={doc: f"Title {doc}" for doc in papers},
        queries={"q": long_title, "r": "No results"},
        positives={"q": {"10", "11"}, "r": {"2"}},
        judgments=3,
    )
    index = Mock(spec=Scholar)
    index.search.side_effect = [
        {"items": [{"id": key} for key in papers[:11]]},
        {"items": []},
    ] * 3
    result = scidocs.evaluate(index, data, details=True)
    assert result["over_16_terms"] == result["over_256_chars"] == 1
    assert result["self_overlap"] == 1
    for i, method in enumerate(scidocs.METHODS):
        assert index.search.call_args_list[2 * i].kwargs == {
            "q": long_title,
            "method": method,
            "limit": 11,
        }
        scores = result[method]
        assert scores["top10"] == {"q": papers[1:11], "r": []}
        assert scores["empty"] == scores["hits"] == 1
        assert scores["Hit@10"] == 0.5
        assert scores["Recall@10"] == 0.25
        ideal = 1 + 1 / math.log2(3)
        assert scores["nDCG@10"] == pytest.approx(1 / math.log2(11) / ideal / 2)
    assert result["paired_nDCG@10"]["semantic_minus_hybrid"]["ties"] == 2


def test_bootstrap_resamples_paired_differences():
    result = scidocs.paired([0.0, 0.5], [0.25, 0.75])
    assert result["difference"] == 0.25
    assert result["interval95"] == [0.25, 0.25]
    assert result["wins"] == 2
