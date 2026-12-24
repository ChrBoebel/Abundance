"""Test optional passage vectors with a tiny deterministic encoder."""

import hashlib
import json
import logging
import sqlite3
import subprocess
import sys

import numpy as np
import pytest

from abundance_research.adapters import passage_vectors as pv

TEXTS = ["apple pear", "apple", "bridge steel", "nothing known"]
WORDS = {"apple": 0, "pear": 1, "bridge": 2, "steel": 3}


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


@pytest.mark.parametrize("state", ["directory", "partial", "corpus", "model"])
def test_missing_vectors_are_noticed_without_reading_passages(
    tmp_path, monkeypatch, caplog, state
):
    directory = tmp_path / "vectors"
    version = "corpus-1"
    if state != "directory":
        path = build(directory)
        if state == "partial":
            path.rename(path.with_suffix(".partial"))
        elif state == "corpus":
            version = "corpus-2"
        else:
            monkeypatch.setattr(pv, "VERSION", "another-model")
    db = database()
    statements = []
    db.set_trace_callback(statements.append)
    # Building the fixture can log progress. Only opening it must be silent.
    caplog.clear()
    caplog.set_level("INFO", logger=pv.__name__)
    assert reopen(directory, db, version) is None
    assert statements == []
    assert caplog.text == ""
    assert directory.exists() == (state != "directory")


def test_existing_vectors_still_need_the_exact_text_digest(tmp_path, monkeypatch):
    path = build(tmp_path)
    db = database()
    statements = []
    db.set_trace_callback(statements.append)
    assert reopen(tmp_path, db).search("apple") and statements == [pv._PASSAGES]
    # The same corpus and model, but a file for other passages of equal size.
    path.rename(path.with_name(path.name.split("-")[0] + "-" + "0" * 24 + ".f32"))
    statements.clear()
    monkeypatch.setattr(pv, "_read", lambda *_: pytest.fail("wrong file was read"))
    assert reopen(tmp_path, db) is None and statements == [pv._PASSAGES]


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


class HashEncoder:
    """Give every text its own dense vector, as a real model does."""

    def __init__(self, fail_after=None):
        self.passages = []
        self.fail_after = fail_after

    def encode(self, texts, *, query=False):
        if not query:
            if self.fail_after is not None and len(self.passages) >= self.fail_after:
                raise RuntimeError("stopped")
            self.passages += texts
        seeds = [int.from_bytes(hashlib.sha256(t.encode()).digest()[:8]) for t in texts]
        rows = [np.random.default_rng(seed).normal(size=pv.DIMENSIONS) for seed in seeds]
        return np.array([row / np.linalg.norm(row) for row in rows], np.float32)


ENGLISH = [f"English passage {i}" for i in range(700)]
GERMAN = [f"Deutsche Passage {i}" for i in range(300)]


@pytest.fixture
def finished(tmp_path):
    """Build the vectors of the prefix corpus."""
    return build(tmp_path, database(ENGLISH), "english", HashEncoder())


def extend(directory, encoder=None, texts=None, prefix="english", version="both"):
    return pv.build_vectors(
        database(texts or ENGLISH + GERMAN),
        version,
        directory=directory,
        encoder=encoder or HashEncoder(),
        workers=2,
        prefix_version=prefix,
    )


def snapshot(directory):
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def test_reused_prefix_equals_a_complete_new_build(tmp_path, finished):
    before = finished.read_bytes()
    # Another splitter once produced as many passages for the same corpus.
    build(tmp_path, database(ENGLISH[::-1]), "english", HashEncoder())
    encoder = HashEncoder()
    path = extend(tmp_path, encoder)
    fresh = build(tmp_path / "fresh", database(ENGLISH + GERMAN), "both", HashEncoder())
    assert path.name == fresh.name and path.read_bytes() == fresh.read_bytes()
    # 64 samples, then everything after the last full chunk of the prefix.
    assert len(encoder.passages) == 64 + 1000 - 512
    assert sorted(encoder.passages[64:]) == sorted((ENGLISH + GERMAN)[512:])
    assert finished.read_bytes() == before and path != finished
    unused = HashEncoder()
    assert extend(tmp_path, unused) == path and unused.passages == []


@pytest.mark.parametrize("copied", [0, 1, 300, 512, 600])
def test_interrupted_reuse_continues_to_the_same_result(tmp_path, finished, copied):
    fresh = build(tmp_path / "fresh", database(ENGLISH + GERMAN), "both", HashEncoder())
    target, _ = pv._location(database(ENGLISH + GERMAN), "both", tmp_path)
    row = 4 * (pv.DIMENSIONS + 1)
    partial = target.with_suffix(".partial")
    partial.write_bytes(fresh.read_bytes()[: copied * row] + b"torn row")
    path = extend(tmp_path)
    ours, expected = (np.fromfile(p, np.float32).reshape(-1, 385) for p in (path, fresh))
    assert np.array_equal(ours[:, :-1], expected[:, :-1])
    assert np.allclose(ours[:, -1], expected[:, -1], atol=1e-6)
    assert not partial.exists()


def test_failure_after_copying_keeps_the_copy(tmp_path, finished):
    with pytest.raises(RuntimeError, match="stopped"):
        extend(tmp_path, HashEncoder(fail_after=64))
    (partial,) = tmp_path.glob("*.partial")
    assert partial.stat().st_size == 512 * 4 * (pv.DIMENSIONS + 1)
    # The copy can also be continued by a normal build.
    encoder = HashEncoder()
    path = build(tmp_path, database(ENGLISH + GERMAN), "both", encoder)
    fresh = build(tmp_path / "fresh", database(ENGLISH + GERMAN), "both", HashEncoder())
    assert len(encoder.passages) == 488 and path.read_bytes() == fresh.read_bytes()


def test_unfinished_build_with_other_vectors_is_not_touched(tmp_path, finished):
    target, _ = pv._location(database(ENGLISH + GERMAN), "both", tmp_path)
    partial = target.with_suffix(".partial")
    partial.write_bytes(np.ones((300, pv.DIMENSIONS + 1), np.float32).tobytes())
    before = snapshot(tmp_path)
    with pytest.raises(pv.EmbeddingError, match="other vectors"):
        extend(tmp_path)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    ("texts", "prefix"),
    [
        ([ENGLISH[1], ENGLISH[0], *ENGLISH[2:], *GERMAN], "english"),
        ([*ENGLISH[:350], "resplit", *ENGLISH[351:], *GERMAN], "english"),
        ([*GERMAN, *ENGLISH], "english"),
        (ENGLISH[:600], "english"),
        (ENGLISH + GERMAN, "another corpus or index version"),
    ],
    ids=["order", "splitter", "position", "shorter", "version"],
)
def test_vectors_of_other_passages_are_refused(tmp_path, finished, texts, prefix):
    before, encoder = snapshot(tmp_path), HashEncoder()
    with pytest.raises(pv.EmbeddingError, match="prefix"):
        extend(tmp_path, encoder, texts, prefix)
    assert encoder.passages == [] and snapshot(tmp_path) == before


def test_vectors_of_another_model_or_only_unfinished_ones_are_refused(
    tmp_path, finished, monkeypatch
):
    with monkeypatch.context() as patch:
        patch.setattr(pv, "VERSION", "another-model")
        with pytest.raises(pv.EmbeddingError, match="no finished vectors"):
            extend(tmp_path)
    finished.rename(finished.with_suffix(".partial"))
    with pytest.raises(pv.EmbeddingError, match="no finished vectors"):
        extend(tmp_path)


@pytest.mark.parametrize("damage", ["short", "nan", "value", "average", "swapped"])
def test_damaged_prefix_vectors_are_refused_and_kept(tmp_path, finished, damage):
    data = np.fromfile(finished, np.float32).reshape(700, -1)
    if damage == "short":
        data = data[:-1]
    elif damage == "nan":
        data[400, 3] = np.nan
    elif damage == "value":
        # The norm stays valid, but the stored average reveals the change.
        data[401, :-1] = np.roll(data[401, :-1], 1)
    elif damage == "average":
        data[401, -1] += 1e-3
    else:
        data = data[::-1]
    data.tofile(finished)
    before = snapshot(tmp_path)
    with pytest.raises(pv.EmbeddingError):
        extend(tmp_path)
    assert snapshot(tmp_path) == before


def test_other_runtime_and_remote_vectors_are_refused(tmp_path, finished):
    class Rounded(HashEncoder):
        def encode(self, texts, *, query=False):
            vectors = super().encode(texts, query=query)
            return vectors if query else np.nextafter(vectors, np.float32(2))

    before = snapshot(tmp_path)
    with pytest.raises(pv.EmbeddingError, match="does not reproduce"):
        extend(tmp_path, Rounded())
    with pytest.raises(pv.EmbeddingError, match="Only local"):
        pv.build_vectors(
            database(),
            "both",
            directory=tmp_path,
            encoder=HashEncoder(),
            space=pv.VectorSpace("remote", 1024, 0.1, 8),
            prefix_version="english",
        )
    assert snapshot(tmp_path) == before


def line(number, text):
    row = {
        "id": f"W{number}",
        "title": f"Title {number}",
        "url": f"https://doi.org/10.1234/{number}",
        "year": 2020,
        "authors": ["Ada Example"],
        "field": "Medicine",
        "license": "cc-by",
        "text": text,
    }
    return json.dumps(row).encode() + b"\n"


@pytest.fixture
def corpora(tmp_path, monkeypatch):
    """Write a small corpus and a longer one that starts with the same bytes."""
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    monkeypatch.delenv("RAG_INDEX_DIR", raising=False)
    monkeypatch.setattr(pv, "_CHUNK", 4)
    long = " ".join(f"Sentence {i} describes a careful measurement." for i in range(90))
    old = b"".join(line(i, f"{long} Study {i}.") for i in range(5))
    small, large = tmp_path / "atlas.jsonl", tmp_path / "atlas-en-de.jsonl"
    small.write_bytes(old)
    large.write_bytes(old + line(6, "Schlaf verbessert das Lernen.") + line(7, long))
    return small, large


def test_command_reuses_the_prefix_of_a_real_corpus_index(corpora, tmp_path, monkeypatch, capsys):
    small, large = corpora
    monkeypatch.setattr(pv, "_encoder", HashEncoder)
    assert pv.main([str(small)]) == 0
    first = capsys.readouterr().out.strip()
    content = pv.Path(first).read_bytes()
    encoder = HashEncoder()
    monkeypatch.setattr(pv, "_encoder", lambda: encoder)
    assert pv.main([str(large), "--reuse-prefix", str(small), "--workers", "2"]) == 0
    path = pv.Path(capsys.readouterr().out.strip())
    assert pv.Path(first).read_bytes() == content
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "fresh"))
    monkeypatch.setattr(pv, "_encoder", HashEncoder)
    assert pv.main([str(large)]) == 0
    fresh = pv.Path(capsys.readouterr().out.strip())
    assert path.name == fresh.name and path.read_bytes() == fresh.read_bytes()
    rows = len(content) // (4 * (pv.DIMENSIONS + 1))
    assert rows > 8 and "Schlaf verbessert das Lernen." in encoder.passages


@pytest.mark.parametrize("change", ["byte", "order", "same", "longer", "open line", "missing", "empty"])
def test_command_requires_an_exact_prefix(corpora, monkeypatch, capsys, change):
    small, large = corpora
    monkeypatch.setattr(pv, "_encoder", HashEncoder)
    assert pv.main([str(small)]) == 0
    monkeypatch.setattr(pv, "_encoder", lambda: pytest.fail("model was loaded"))
    lines = small.read_bytes().splitlines(keepends=True)
    if change == "byte":
        large.write_bytes(large.read_bytes().replace(b"Study 3", b"Study 8"))
    elif change == "order":
        large.write_bytes(b"".join([lines[1], lines[0], *lines[2:], line(9, "New text.")]))
    elif change == "same":
        large.write_bytes(small.read_bytes())
    elif change == "longer":
        small.write_bytes(large.read_bytes() + line(9, "New text."))
    elif change == "open line":
        small.write_bytes(small.read_bytes()[:-1])
    elif change == "missing":
        small.unlink()
    else:
        small.write_bytes(b"")
    directory = pv.vector_directory()
    before = snapshot(directory)
    with pytest.raises(SystemExit) as caught:
        pv.main([str(large), "--reuse-prefix", str(small)])
    assert caught.value.code == 2 and snapshot(directory) == before


def test_command_never_reuses_remote_vectors(corpora, capsys):
    small, large = corpora
    options = ["--provider", "openrouter", "--max-cost-usd", "1"]
    with pytest.raises(SystemExit):
        pv.main([str(large), *options, "--reuse-prefix", str(small)])
    assert "only with local vectors" in capsys.readouterr().err
