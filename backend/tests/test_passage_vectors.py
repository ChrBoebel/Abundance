"""Test optional passage vectors with a tiny deterministic encoder."""

import logging
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from abundance_research.adapters import passage_vectors as pv

TEXTS = ["apple pear", "apple", "bridge steel", "nothing known"]
WORDS = {"apple": 0, "pear": 1, "bridge": 2, "steel": 3}


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_directory_keeps_vectors_outside_the_checkout(monkeypatch, blank):
    monkeypatch.setenv("RAG_VECTOR_DIR", blank)
    assert pv.vector_directory() == Path.home() / ".cache/abundance/rag-vectors"


class FakeEncoder:
    """Map known words to axes, and everything else to a shared direction."""

    def __init__(self, fail_after=None):
        self.passages = []
        self.fail_after = fail_after

    def encode(self, texts, *, query=False):
        result = np.zeros((len(texts), pv.DIMENSIONS), np.float32)
        for row, text in zip(result, texts):
            if not query:
                if (
                    self.fail_after is not None
                    and len(self.passages) >= self.fail_after
                ):
                    raise RuntimeError("stopped")
                self.passages.append(text)
            row[[WORDS.get(word, 9) for word in text.split()]] = 1
            row /= np.linalg.norm(row)
        return result


def database(texts=TEXTS):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE passages(passage INTEGER PRIMARY KEY, text TEXT)")
    db.executemany("INSERT INTO passages(text) VALUES(?)", [(text,) for text in texts])
    return db


def build(directory, db=None, version="corpus-1", encoder=None):
    encoder = encoder or FakeEncoder()
    return pv.build_vectors(
        db or database(), version, directory=directory, encoder=encoder, workers=1
    )


def reopen(directory, db=None, version="corpus-1"):
    return pv.PassageVectors.open(
        db or database(), version, directory=directory, encoder=FakeEncoder()
    )


def test_search_returns_passage_ids_above_the_minimum(tmp_path):
    build(tmp_path)
    vectors = reopen(tmp_path)
    assert [passage for passage, _ in vectors.search("apple")] == [2, 1]
    assert [passage for passage, _ in vectors.search("apple", limit=1)] == [2]
    assert vectors.search("apple", limit=0) == vectors.search("  ") == []


def test_general_similarity_is_not_evidence(tmp_path):
    build(tmp_path)
    # The unrelated text matches this question perfectly, but it matches every
    # reference question equally well.
    assert reopen(tmp_path).search("unrelated") == []


@pytest.mark.parametrize(
    ("texts", "version"),
    [
        (TEXTS, "corpus-2"),
        ([*TEXTS[:-1], "changed"], "corpus-1"),
        (TEXTS[:-1], "corpus-1"),
    ],
    ids=["corpus", "text", "count"],
)
def test_other_indexes_never_reuse_the_vectors(tmp_path, texts, version):
    build(tmp_path)
    assert reopen(tmp_path, database(texts), version) is None


def test_model_version_is_part_of_the_cache_key(tmp_path, monkeypatch):
    build(tmp_path)
    monkeypatch.setattr(pv, "VERSION", "another-model")
    assert reopen(tmp_path) is None


@pytest.mark.parametrize("damage", ["short", "nan", "zero"])
def test_damaged_vectors_disable_semantic_search_and_can_be_rebuilt(tmp_path, damage):
    path = build(tmp_path)
    data = np.fromfile(path, np.float32)
    if damage == "short":
        data = data[:-1]
    else:
        data[: pv.DIMENSIONS] = np.nan if damage == "nan" else 0
    data.tofile(path)
    assert reopen(tmp_path) is None
    build(tmp_path)
    assert reopen(tmp_path) is not None


def test_missing_vectors_load_no_model(tmp_path, monkeypatch):
    monkeypatch.setattr(pv, "_encoder", lambda: pytest.fail("model was loaded"))
    assert pv.PassageVectors.open(database(), "corpus-1", directory=tmp_path) is None
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("error", [ImportError, ValueError])
def test_missing_model_keeps_lexical_search(tmp_path, monkeypatch, caplog, error):
    build(tmp_path)

    def fail():
        raise error("private path")

    monkeypatch.setattr(pv, "_encoder", fail)
    with caplog.at_level(logging.WARNING):
        assert (
            pv.PassageVectors.open(database(), "corpus-1", directory=tmp_path) is None
        )
    assert "private path" not in caplog.text


def test_failed_query_differs_from_an_empty_result(tmp_path, monkeypatch):
    build(tmp_path)
    vectors = reopen(tmp_path)
    monkeypatch.setattr(vectors._encoder, "encode", lambda *_, **__: 1 / 0)
    assert vectors.search("apple") is None


def test_build_resumes_and_finished_vectors_are_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(pv, "_CHUNK", 1)
    with pytest.raises(RuntimeError, match="stopped"):
        build(tmp_path, encoder=FakeEncoder(fail_after=2))
    assert reopen(tmp_path) is None
    (partial,) = tmp_path.glob("*.partial")
    with partial.open("ab") as stream:
        stream.write(b"torn row")
    resumed, unused = FakeEncoder(), FakeEncoder()
    path = build(tmp_path, encoder=resumed)
    assert resumed.passages == TEXTS[2:]
    assert build(tmp_path, encoder=unused) == path and unused.passages == []
    fresh = build(tmp_path / "fresh")
    assert path.read_bytes() == fresh.read_bytes()
    assert [item.name for item in tmp_path.glob("*.partial")] == []


def test_second_builder_is_refused(tmp_path):
    fcntl = pytest.importorskip("fcntl")
    target, _ = pv._location(database(), "corpus-1", tmp_path)
    with target.with_suffix(".partial").open("ab") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="Another process"):
            build(tmp_path)


def test_gaps_in_passage_ids_are_rejected(tmp_path):
    db = database()
    db.execute("DELETE FROM passages WHERE passage=2")
    with pytest.raises(ValueError, match="count up"):
        build(tmp_path, db)
    assert reopen(tmp_path, db) is None


def test_fusion_orders_only_accepted_passages():
    fused = pv.fuse([(3, 9.0), (1, 8.0)], [(1, 0.2), (7, 0.1)])
    assert [passage for passage, _ in fused] == [1, 3, 7]
    assert pv.fuse([], []) == []
    assert [passage for passage, _ in pv.fuse([(5, 1.0)], [(6, 1.0)])] == [5, 6]


def test_import_works_without_unix_file_locks():
    code = (
        "import sys; sys.modules['fcntl'] = None; "
        "import abundance_research.adapters.passage_vectors"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
