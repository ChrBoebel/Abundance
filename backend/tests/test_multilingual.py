"""Exercise the optional local E5 path without downloading a model."""

import io
import json

import numpy as np
import pytest

from abundance_research import scholar_multilingual as multilingual
from abundance_research.scholar import Scholar
from abundance_research.scholar_index import build, corpus, generation


class StubEncoder:
    """Represent a phrase by its number at a unit vector coordinate."""

    def encode(self, texts, *, query=False):
        result = np.zeros((len(texts), multilingual.DIMENSIONS), dtype=np.float32)
        for i, text in enumerate(texts):
            result[i, int(text.split()[-1])] = 1
        return result


def test_reorders_batches_and_restores_row_alignment():
    titles = [("x " * (70 - i)) + str(i) for i in range(70)]
    mat = multilingual.encode_titles(StubEncoder(), titles)
    np.testing.assert_array_equal(mat.argmax(axis=1), np.arange(70))


def test_padding_does_not_change_cosines():
    states = np.array(
        [[[3.0, 0.0], [0.0, 4.0], [5.0, 7.0]], [[0.0, 2.0], [5.0, 2.0], [6.0, 5.0]]],
        dtype=np.float32,
    )
    vectors = multilingual.pool(states, np.array([[1, 1, 0], [1, 0, 0]]))
    np.testing.assert_allclose(vectors, [[0.6, 0.8], [0.0, 1.0]])
    with pytest.raises(ValueError):
        multilingual.pool(states, np.zeros((2, 3)))


def test_checksums_and_download_opt_in(monkeypatch, tmp_path):
    monkeypatch.setattr(multilingual, "FILES", {"file": "invalid"})
    calls = []

    def download(*args, **kwargs):
        calls.append(True)
        return io.BytesIO(b"wrong")

    monkeypatch.setattr(multilingual, "urlopen", download)
    with pytest.raises(ValueError, match="Missing"):
        multilingual.verify_files(tmp_path)
    assert calls == []
    with pytest.raises(ValueError, match="Checksum"):
        multilingual.verify_files(tmp_path, download=True)
    assert calls == [True] and not list(tmp_path.iterdir())


def test_resume_index_filters_and_exact_doi(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(multilingual, "BLOCK", 8)
    monkeypatch.setattr(multilingual, "Encoder", StubEncoder)
    path = tmp_path / "works.jsonl"
    works = [
        dict(
            id=f"W{i}",
            title=f"Publication {i}",
            year=1900 + i,
            doi=f"10.1234/abc.{i}",
            field="Mathematics",
            openAccess=bool(i % 2),
            authors=[],
            venue="",
            keywords=[],
            references=[],
            citations=i,
        )
        for i in range(112)
    ]
    path.write_text("".join(json.dumps(w) + "\n" for w in works))
    directory = build(path, generation(path))
    index = Scholar(directory)
    with pytest.raises(ValueError, match="Semantic index"):
        index.search("Beispiel 3", method="semantic")
    multilingual.build_embeddings(directory, StubEncoder())
    monkeypatch.setattr(
        multilingual, "encode_titles", lambda *_: pytest.fail("block cache ignored")
    )
    multilingual.build_embeddings(directory, StubEncoder())
    index = Scholar(directory)
    assert index.search("Beispiel 3", method="semantic")["items"] == [works[3]]
    assert index.search("Beispiel 3", method="semantic", oa=False)["total"] == 0
    assert index.search("Beispiel 3", method="semantic", since=2010)["total"] == 0
    assert index.search("10.1234/abc.5", method="semantic")["items"] == [works[5]]
    assert index.search()["semanticAvailable"] is True
    assert index.statistics["openAccess"] == 56
    assert index.statistics["withDoi"] == 112
    assert index.statistics["fields"] == {"Mathematics": 112}
    assert index.statistics["years"]["2011"] == 1
    assert index.statistics["links"] == 0
    np.save(directory / multilingual.ARRAY, np.zeros(7))
    assert Scholar(directory).neural is None


def test_select_freshest_dataset_and_explicit_version(tmp_path, monkeypatch):
    monkeypatch.delenv("SCHOLAR_DATASET", raising=False)
    assert corpus(tmp_path).name == "sample.jsonl"
    (tmp_path / "works.jsonl").touch()
    assert corpus(tmp_path).name == "works.jsonl"
    (tmp_path / "extended.jsonl").touch()
    assert corpus(tmp_path).name == "extended.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "sample")
    assert corpus(tmp_path).name == "sample.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "invalid")
    with pytest.raises(ValueError):
        corpus(tmp_path)
