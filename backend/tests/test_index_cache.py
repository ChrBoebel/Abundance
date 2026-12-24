"""Test optional reuse of the lexical index across processes."""

import json
import logging
import os
import sqlite3
from pathlib import Path

import pytest

from abundance_research.adapters import (
    LocalCorpusEvidenceSource,
    index_cache,
    local_corpus,
)
from abundance_research.application.errors import ResearchFailure

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "rag-sample.jsonl"
QUESTIONS = Path(__file__).resolve().parents[1] / "evals" / "rag_questions.json"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    monkeypatch.delenv("RAG_INDEX_DIR", raising=False)


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    directory = tmp_path / "index"
    monkeypatch.setenv("RAG_INDEX_DIR", str(directory))
    return directory


@pytest.fixture
def corpus(tmp_path) -> Path:
    path = tmp_path / "corpus.jsonl"
    path.write_bytes(SAMPLE.read_bytes())
    return path


def answers(source: LocalCorpusEvidenceSource) -> list:
    questions = [item["question"] for item in json.loads(QUESTIONS.read_text("utf-8"))]
    return [source.retrieve(question) for question in questions]


def forbid_build(monkeypatch) -> None:
    monkeypatch.setattr(
        LocalCorpusEvidenceSource, "_fill", lambda *_: pytest.fail("index was rebuilt")
    )


def test_stored_index_gives_identical_hits_without_a_rebuild(corpus, cache, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delenv("RAG_INDEX_DIR")
        memory = LocalCorpusEvidenceSource(corpus)
        expected = answers(memory)
        assert not cache.exists()
    assert answers(LocalCorpusEvidenceSource(corpus)) == expected

    forbid_build(monkeypatch)
    reused = LocalCorpusEvidenceSource(corpus)
    assert answers(reused) == expected
    assert reused.observability_artifacts("") == memory.observability_artifacts("")
    passages = "SELECT passage, text FROM passages ORDER BY passage"
    assert reused._db.execute(passages).fetchall() == memory._db.execute(passages).fetchall()
    with pytest.raises(sqlite3.OperationalError):
        reused._db.execute("DELETE FROM passages")


def test_only_one_private_read_only_file_is_published(corpus, cache):
    LocalCorpusEvidenceSource(corpus).retrieve("Homeoffice")
    (path,) = cache.iterdir()
    assert path.suffix == ".sqlite"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o400
        assert cache.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize("damage", ["flip", "truncate", "empty"])
def test_damaged_index_is_rebuilt_without_leaking_details(corpus, cache, caplog, damage):
    expected = answers(LocalCorpusEvidenceSource(corpus))
    (path,) = cache.iterdir()
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.chmod(0o600)
    path.write_bytes({"flip": data, "truncate": data[:-1], "empty": b""}[damage])

    with caplog.at_level(logging.WARNING):
        assert answers(LocalCorpusEvidenceSource(corpus)) == expected
    assert "damaged" in caplog.text and str(cache) not in caplog.text
    assert len(list(cache.iterdir())) == 1


def test_corpus_and_settings_never_share_an_index(corpus, cache, monkeypatch):
    first = LocalCorpusEvidenceSource(corpus)
    keys = {first._index_key(), LocalCorpusEvidenceSource(corpus, passage_chars=600)._index_key()}
    for name in ("INDEX_VERSION", "_LAYOUT_VERSION"):
        with monkeypatch.context() as patch:
            patch.setattr(local_corpus, name, "other")
            keys.add(first._index_key())
    corpus.write_bytes(corpus.read_bytes() + b"\n")
    keys.add(LocalCorpusEvidenceSource(corpus)._index_key())
    assert len(keys) == 5


def test_corpus_replaced_after_startup_is_never_published_or_mislabeled(corpus, cache):
    original = LocalCorpusEvidenceSource(corpus)
    expected = answers(original)
    waiting = LocalCorpusEvidenceSource(corpus)
    lines = corpus.read_bytes().splitlines(keepends=True)
    corpus.write_bytes(b"".join(lines[:3]))
    late = LocalCorpusEvidenceSource(corpus)
    corpus.write_bytes(b"".join(lines[:2]))

    # The stored index still belongs to the version this source has announced.
    assert answers(waiting) == expected
    with pytest.raises(ResearchFailure):
        late.retrieve("Homeoffice")
    assert len(list(cache.iterdir())) == 1


def test_unusable_directory_falls_back_to_memory(corpus, tmp_path, monkeypatch, caplog):
    blocked = tmp_path / "file"
    blocked.write_text("")
    monkeypatch.setenv("RAG_INDEX_DIR", str(blocked))
    assert LocalCorpusEvidenceSource(corpus).retrieve("Homeoffice Fluktuation")
    assert "Persistent lexical index disabled" in caplog.text
    assert str(blocked) not in caplog.text


@pytest.mark.skipif(os.name != "posix", reason="needs POSIX permissions")
def test_directory_writable_by_others_is_not_trusted(corpus, cache):
    cache.mkdir()
    cache.chmod(0o777)
    assert LocalCorpusEvidenceSource(corpus).retrieve("Homeoffice Fluktuation")
    assert list(cache.iterdir()) == []


def test_failed_write_leaves_nothing_behind(corpus, cache, monkeypatch):
    def full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(index_cache, "_publish", full)
    assert LocalCorpusEvidenceSource(corpus).retrieve("Homeoffice Fluktuation")
    monkeypatch.undo()
    monkeypatch.setenv("RAG_INDEX_DIR", str(cache))

    with pytest.raises(ValueError, match="stopped"):
        index_cache.open_index(cache, "key", lambda _: (_ for _ in ()).throw(ValueError("stopped")))
    assert list(cache.iterdir()) == []


@pytest.mark.parametrize("state", ["unset", "absent", "empty", "damaged", "shared"])
def test_a_prepared_source_never_builds_or_writes(corpus, cache, monkeypatch, state):
    if state in {"damaged", "shared"}:
        LocalCorpusEvidenceSource(corpus).retrieve("Homeoffice")
        (path,) = cache.iterdir()
        path.chmod(0o600)
        if state == "damaged":
            path.write_bytes(path.read_bytes()[:-1])
        else:
            cache.chmod(0o777)
    elif state == "empty":
        cache.mkdir(mode=0o700)
    elif state == "unset":
        monkeypatch.delenv("RAG_INDEX_DIR")
    before = [(item, item.read_bytes()) for item in cache.glob("*")]
    forbid_build(monkeypatch)
    source = LocalCorpusEvidenceSource(corpus, prepared_only=True)
    if state == "shared" and os.name != "posix":
        pytest.skip("needs POSIX permissions")
    with pytest.raises(ResearchFailure):
        source.status()
    assert [(item, item.read_bytes()) for item in cache.glob("*")] == before
    assert cache.exists() == (state not in {"unset", "absent"})


def test_a_prepared_source_answers_like_the_default(corpus, cache, monkeypatch):
    default = LocalCorpusEvidenceSource(corpus)
    expected = answers(default)
    forbid_build(monkeypatch)
    prepared = LocalCorpusEvidenceSource(corpus, prepared_only=True)
    assert answers(prepared) == expected
    assert prepared.status() == default.status() == local_corpus.CorpusStatus(16, None, None)
