"""Exercise the optional local E5 path without downloading a model."""

import io
import json
import sqlite3
import threading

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


class SpreadEncoder:
    """Return distinct unit vectors and optionally stop after some batches."""

    def __init__(self, batches=None):
        self.batches = batches
        self.titles = []
        self.threads = set()
        self.lock = threading.Lock()

    def encode(self, texts, *, query=False):
        with self.lock:
            if self.batches is not None and self.batches <= 0:
                raise RuntimeError("stopped")
            self.batches = None if self.batches is None else self.batches - 1
            self.titles += texts
            self.threads.add(threading.get_ident())
        numbers = np.array([int(text.split()[-1]) for text in texts])
        result = np.zeros((len(texts), multilingual.DIMENSIONS), np.float32)
        result[np.arange(len(texts)), numbers % 300] = 0.6
        result[:, 300] = 0.8
        return result


@pytest.fixture
def titles_only(tmp_path, monkeypatch):
    monkeypatch.setattr(multilingual, "BLOCK", 40)
    directory = tmp_path / "index"
    directory.mkdir()
    with sqlite3.connect(directory / "papers.db") as db:
        db.execute("CREATE TABLE papers(title TEXT)")
        db.executemany(
            "INSERT INTO papers(rowid, title) VALUES(?,?)",
            [(i, "x " * (i % 7) + str(i)) for i in range(150)],
        )
    return directory


def test_workers_and_in_place_build_match_the_default_file(titles_only):
    target = titles_only / multilingual.ARRAY
    multilingual.build_embeddings(titles_only, SpreadEncoder())
    expected = target.read_bytes()
    cache = titles_only.parent / (multilingual.VERSION + "-blocks")
    blocks = {path.name: path.read_bytes() for path in cache.iterdir()}
    assert len(blocks) == 4

    # Existing blocks are read, and nothing is encoded or added.
    target.unlink()
    removed = sorted(blocks)[0]
    (cache / removed).unlink()
    encoder = SpreadEncoder()
    multilingual.build_embeddings(titles_only, encoder, workers=3, cache_blocks=False)
    assert target.read_bytes() == expected
    assert 0 < len(encoder.titles) <= 40
    del blocks[removed]
    assert {path.name: path.read_bytes() for path in cache.iterdir()} == blocks

    # The default path gives the same file with several workers.
    target.unlink()
    for path in cache.iterdir():
        path.unlink()
    multilingual.build_embeddings(titles_only, SpreadEncoder(), workers=3)
    assert target.read_bytes() == expected


@pytest.mark.parametrize("damage", ["none", "torn", "zeros", "header"])
def test_in_place_build_resumes_after_the_last_intact_block(
    titles_only, tmp_path, damage
):
    target = titles_only / multilingual.ARRAY
    partial = titles_only / (multilingual.ARRAY + ".partial")
    with pytest.raises(RuntimeError, match="stopped"):
        # A block of 40 titles needs two batches.
        multilingual.build_embeddings(titles_only, SpreadEncoder(4), cache_blocks=False)
    assert not target.exists()
    assert not list(tmp_path.glob("*-blocks"))
    remaining = 70
    if damage == "torn":
        partial.write_bytes(partial.read_bytes() + b"torn")
    elif damage == "zeros":
        # The second block was never written to disk.
        content = partial.read_bytes()
        partial.write_bytes(
            content[: -40 * multilingual.DIMENSIONS * 4 // 2]
            + bytes(40 * multilingual.DIMENSIONS * 2)
        )
        remaining = 110
    elif damage == "header":
        partial.write_bytes(b"other" + partial.read_bytes())
        remaining = 150
    encoder = SpreadEncoder()
    multilingual.build_embeddings(titles_only, encoder, cache_blocks=False)
    assert len(encoder.titles) == remaining
    assert not partial.exists()
    rows = np.load(target)
    np.testing.assert_array_equal(rows[:, :300].argmax(axis=1), np.arange(150))
    # A finished array is kept.
    idle = SpreadEncoder()
    multilingual.build_embeddings(titles_only, idle, cache_blocks=False)
    assert idle.titles == []


def test_second_in_place_build_is_refused(titles_only):
    fcntl = pytest.importorskip("fcntl")
    with (titles_only / (multilingual.ARRAY + ".partial")).open("ab") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="Another process"):
            multilingual.build_embeddings(
                titles_only, SpreadEncoder(), cache_blocks=False
            )


@pytest.mark.parametrize(
    ("arguments", "threads", "workers", "cached"),
    [
        ([], 4, 1, True),
        (["--threads", "8"], 8, 1, True),
        (["--workers", "6", "--no-block-cache"], 1, 6, False),
        (["--workers", "3", "--threads", "2"], 2, 3, True),
        (["--workers", "4", "--threads", "2"], None, None, None),
        (["--workers", "7"], None, None, None),
    ],
)
def test_command_limits_the_total_number_of_threads(
    tmp_path, monkeypatch, arguments, threads, workers, cached
):
    calls = []
    monkeypatch.setattr(multilingual, "corpus", lambda data: tmp_path)
    monkeypatch.setattr(multilingual, "build", lambda path, version: tmp_path)
    monkeypatch.setattr(multilingual, "Encoder", lambda **options: options["threads"])
    monkeypatch.setattr(
        multilingual,
        "build_embeddings",
        lambda *args, **options: calls.append((args, options)),
    )
    monkeypatch.setattr("sys.argv", ["program", *arguments])
    if threads is None:
        with pytest.raises(SystemExit):
            multilingual.main()
        assert calls == []
    else:
        multilingual.main()
        assert calls == [
            ((tmp_path, threads), {"workers": workers, "cache_blocks": cached})
        ]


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
    # The atlas needs an explicit choice because its index is very large.
    (tmp_path / "atlas.jsonl").touch()
    assert corpus(tmp_path).name == "extended.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "atlas")
    assert corpus(tmp_path).name == "atlas.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "sample")
    assert corpus(tmp_path).name == "sample.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "invalid")
    with pytest.raises(ValueError):
        corpus(tmp_path)
