"""Memory aids for large catalogs must not change a single result or score."""

import json
import logging
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from itertools import product
from threading import Thread

import numpy as np
import pytest

from abundance_research import scholar, scholar_vectors
from abundance_research.scholar import Scholar, _CommonTerms, _stems
from abundance_research.scholar_index import build, generation
from abundance_research.scholar_vectors import Shortlist, closest
from evals import atlas_latency

WORDS = "sleep memory graph neural climate energy protein folding cancer trial".split()


@pytest.fixture(scope="module")
def directory(tmp_path_factory):
    root = tmp_path_factory.mktemp("speed")
    rng = np.random.default_rng(3)
    papers = []
    for i in range(900):
        # Every third title repeats, so identical vectors tie at the cutoff.
        words = ["protein", "folding"] if i % 3 == 0 else rng.choice(WORDS, 4).tolist()
        papers.append(
            {
                "id": f"W{i}",
                "title": " ".join(words),
                "year": int(rng.integers(2015, 2025)),
                "doi": f"10.1000/{i}",
                "authors": ["Ada Example"],
                "url": f"https://doi.org/10.1000/{i}",
                "venue": "Studies in Science",
                "source": "OpenAlex",
                "field": ["Health", "Energy"][i % 2],
                "openAccess": [None, True, False][i % 3],
                "citations": int(rng.integers(0, 4)),
                "references": [],
                "keywords": ["Science"],
            }
        )
    path = root / "sample.jsonl"
    path.write_text("\n".join(map(json.dumps, papers)))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCHOLAR_CACHE_DIR", str(root / "cache"))
        return build(path, generation(path))


@pytest.fixture
def large(monkeypatch):
    """Treat the test catalog like one with millions of works."""
    monkeypatch.setattr(scholar, "LARGE", 1)
    monkeypatch.setattr(_CommonTerms, "minimum", 200)


@pytest.fixture
def index(directory, large):
    index = Scholar(directory)
    assert index.warmed.wait(30)
    assert index._shortlists[0]._codes is not None and index._common._terms
    return index


def test_all_paths_equal_a_full_scan_including_ties(directory, index):
    plain = atlas_latency.without_memory(index, directory)
    queries = ["", "protein folding", "science", "studies of sleep", '"protein folding"', "zzzz"]
    for q, field, since, oa, sort in product(
        queries, ["", "Energy", "Missing"], [0, 2020, 2100], [None, True], ["relevance", "year"]
    ):
        for method, offset in product(["hybrid", "lexical"], [0, 95]):
            arguments = (q, field, since, oa, sort, offset, 20, method, True)
            assert index.search(*arguments) == plain.search(*arguments), arguments
    for row in range(0, 900, 50):
        assert index.paper(f"W{row}") == plain.paper(f"W{row}")


def test_equal_scores_at_the_cutoff_keep_row_order(index):
    vector = index.vectors.vector("protein folding")
    everything = np.ones(900, bool)
    rows, scores = index._shortlists[0].nearest(vector, everything, 0.65, 100)
    # 300 works share this title. The first 100 of them are the result.
    assert len(set(scores)) == 1
    assert rows.tolist() == list(range(0, 300, 3))
    expected = closest(index.vectors.similarities("protein folding"), np.arange(900), 0.65, 100)
    assert np.array_equal(rows, expected[0]) and np.array_equal(scores, expected[1])


@pytest.mark.parametrize("dimensions", [5, 128, 384])
def test_shortlist_is_exact_for_random_vectors_and_every_filter(tmp_path, dimensions):
    rng = np.random.default_rng(dimensions)
    matrix = rng.normal(size=(5000, dimensions)).astype(np.float32)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    matrix[7] = 0  # A work without known words.
    matrix[4000:4200] = matrix[11]
    np.save(tmp_path / "matrix.npy", matrix)
    documents = np.load(tmp_path / "matrix.npy", mmap_mode="r")
    shortlist = Shortlist(documents)
    shortlist.load()
    assert np.all(shortlist._error < 0.05)
    for query, least, k, share in product([11, 60], [-2, 0.2, 1.5], [1, 100, 9000], [0, 0.01, 1]):
        eligible = rng.random(5000) < share
        found = shortlist.nearest(matrix[query], eligible, least, k)
        scores = np.einsum("ij,j->i", documents, matrix[query])
        rows = [row for row in np.lexsort((np.arange(5000), -scores)) if eligible[row] and scores[row] >= least]
        assert found is not None and found[0].tolist() == rows[:k]
        assert np.array_equal(found[1], scores[rows[:k]])


def test_common_terms_add_up_to_the_exact_bm25_score(index):
    with index.connect() as db:
        for terms in (
            ["science", "sleep"],
            ["sleep", "science", "study", "studies"],
            ["naïve", "health"],
            ["health"],
            ["protein folding"],
            ["zzzz"],
        ):
            fast, plain = np.zeros(900), np.zeros(900)
            index._common.add_scores(db, terms, fast)
            _CommonTerms().add_scores(db, terms, plain)
            assert np.array_equal(fast, plain), terms
    assert _stems(["studies", "Naïve", "protein folding", "c++"]) == ["studi", "naiv", None, "c"]


def test_memory_limits_and_switch_fall_back_to_full_scans(directory, large, monkeypatch, caplog):
    plain = Scholar(directory)
    assert plain.warmed.wait(30)
    expected = plain.search("protein folding science", profile=True)
    with monkeypatch.context() as patch:
        patch.setenv("SCHOLAR_SEARCH_MEMORY", "0")
        disabled = Scholar(directory)
        assert disabled.warmed.wait(30)
    assert disabled._shortlists == [] and disabled._common._terms == {}
    monkeypatch.setattr(scholar_vectors, "_available_memory", lambda: 1000)
    with caplog.at_level(logging.WARNING):
        small = Scholar(directory)
        assert small.warmed.wait(30)
    assert small._shortlists[0]._codes is None and "Not enough free memory" in caplog.text
    for index in (disabled, small):
        assert index.search("protein folding science", profile=True) == expected


def test_damaged_vectors_do_not_block_requests(directory, tmp_path):
    np.save(tmp_path / "short.npy", np.ones((3000, 8), np.float32))
    documents = np.load(tmp_path / "short.npy", mmap_mode="r")
    with (tmp_path / "short.npy").open("r+b") as stream:
        stream.truncate(1000)
    shortlist = Shortlist(documents)
    shortlist.load()
    assert shortlist.nearest(np.ones(8, np.float32), np.ones(3000, bool), 0, 5) is None


def test_small_catalogs_use_no_extra_memory(directory):
    index = Scholar(directory)
    assert index.warmed.is_set()
    assert index._shortlists == [] and index._common._terms == {}


def test_another_vector_source_is_never_answered_by_the_shortlist(directory, index, monkeypatch):
    other = copy(index)
    other.vectors = scholar_vectors.Vectors(directory)
    called = []
    monkeypatch.setattr(other.vectors, "similarities", lambda query: called.append(query))
    other.search("protein folding")
    assert called == ["protein folding"]


def test_requests_during_and_after_warming_agree(directory, large):
    index = Scholar(directory)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: index.search("protein science"), range(40)))
    assert index.warmed.wait(30)
    assert all(result == index.search("protein science") for result in results)


def test_latency_report_checks_every_case(directory, large):
    report = atlas_latency.measure(directory, repeat=1, parallel=4, verify=True)
    assert report["works"] == 900 and len(report["cases"]) == len(atlas_latency.CASES)
    assert all(row["equal"] for row in report["cases"])


class TitleIndex:
    """Replace the optional neural index, which needs a model."""

    def __init__(self, directory, size):
        self.documents = np.random.default_rng(1).normal(size=(size, 16)).astype(np.float32)
        self.documents /= np.linalg.norm(self.documents, axis=1, keepdims=True)

    def vector(self, query):
        return self.documents[len(query)]

    def similarities(self, query):
        return np.einsum("ij,j->i", self.documents, self.vector(query))


def within(seconds, function):
    """Fail instead of blocking the test run if a search never returns."""
    results = []
    thread = Thread(target=lambda: results.append(function()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert results, "The search is still waiting"
    return results[0]


@pytest.mark.parametrize(
    ("failure", "copies"),
    [
        ("nothing", [True, True]),
        ("lengths", [True, True]),
        ("first copy", [False, True]),
        ("second copy", [True, False]),
        ("thread", [False, False]),
        ("exit", [True, False]),
    ],
)
def test_no_warm_up_failure_blocks_a_search(directory, tmp_path, large, monkeypatch, caplog, failure, copies):
    target = tmp_path / "index"
    shutil.copytree(directory, target)
    (target / scholar.ARRAY).touch()
    monkeypatch.setattr(scholar, "NeuralIndex", TitleIndex)
    compress = Shortlist._compress

    def fail_one(shortlist):
        if (shortlist.documents.shape[1] == 16) == (failure == "second copy"):
            raise ValueError("private detail")
        compress(shortlist)

    def fail_lengths(_):
        # SystemExit is no Exception and ends the thread at once.
        raise SystemExit if failure == "exit" else sqlite3.OperationalError("private detail")

    def no_thread(_):
        raise RuntimeError("can't start new thread")

    threads, exits = [], []

    class WarmUpThread(Thread):
        """Record the simulated exit after it has ended the whole warm-up."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            threads.append(self)

        def run(self):
            try:
                super().run()
            except SystemExit as error:
                exits.append(error)

    with monkeypatch.context() as patch:
        patch.setattr(scholar, "Thread", WarmUpThread)
        if failure.endswith("copy"):
            patch.setattr(Shortlist, "_compress", fail_one)
        elif failure in {"lengths", "exit"}:
            patch.setattr(Scholar, "_read_lengths", fail_lengths)
        elif failure == "thread":
            patch.setattr(scholar.Thread, "start", no_thread)
        index = Scholar(target)
        (thread,) = threads
        if failure != "thread":
            assert index.warmed.wait(10)
            # The event is set before the thread ends.
            thread.join(10)
        assert not thread.is_alive()
    assert len(exits) == (failure == "exit")
    assert index.warmed.is_set()
    assert [shortlist._codes is not None for shortlist in index._shortlists] == copies
    assert "private detail" not in caplog.text
    plain = atlas_latency.without_memory(index, target)
    for method in ("hybrid", "semantic", "lexical"):
        result = within(10, lambda: index.search("protein science", method=method))
        assert result == plain.search("protein science", method=method)
        assert result["items"]


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


HOST = {"proc/meminfo": "MemTotal: 9000 kB\nMemAvailable: 8000 kB\n"}
V2, V1 = "sys/fs/cgroup", "sys/fs/cgroup/memory"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({}, 8_192_000),
        # Version 2: cached files count as free, and "max" is no limit.
        (
            {
                "proc/self/cgroup": "0::/\n",
                f"{V2}/memory.max": "5000000\n",
                f"{V2}/memory.current": "4000000\n",
                f"{V2}/memory.stat": "file 9\ninactive_file 500000\n",
            },
            1_500_000,
        ),
        (
            {
                "proc/self/cgroup": "0::/a/b\n",
                f"{V2}/a/b/memory.max": "max\n",
                f"{V2}/a/memory.max": "3000000\n",
                f"{V2}/a/memory.current": "1000000\n",
                f"{V2}/a/memory.stat": "",
            },
            2_000_000,
        ),
        # Version 1 in a container names the host's group, which is not visible.
        (
            {
                "proc/self/cgroup": "5:cpu:/x\n4:memory:/docker/abc\n0::/x\n",
                f"{V1}/memory.limit_in_bytes": "2000000\n",
                f"{V1}/memory.usage_in_bytes": "1500000\n",
                f"{V1}/memory.stat": "inactive_file 1\ntotal_inactive_file 100000\n",
            },
            600_000,
        ),
        # Version 1 without a limit reports a huge number.
        (
            {
                "proc/self/cgroup": "4:memory:/\n",
                f"{V1}/memory.limit_in_bytes": "9223372036854771712\n",
                f"{V1}/memory.usage_in_bytes": "1\n",
                f"{V1}/memory.stat": "",
            },
            8_192_000,
        ),
    ],
)
def test_available_memory_respects_container_limits(tmp_path, files, expected):
    write(tmp_path, HOST | files)
    assert scholar_vectors._available_memory(tmp_path) == expected


def test_unknown_memory_is_not_a_limit(tmp_path):
    assert scholar_vectors._available_memory(tmp_path) == float("inf")
