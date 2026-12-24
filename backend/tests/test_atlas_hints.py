"""Compare two synthetic catalogs through the real evaluator, exporter and ranker."""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from abundance_research import scholar, scholar_vectors
from abundance_research import scholar_eval_full as evaluator
from abundance_research.scholar import Scholar
from abundance_research.scholar_index import build, generation
from evals import atlas_hints, title_hints
from evals.atlas_hints import METHODS, compare

RECORDED_SIZE = title_hints.METADATA["size"]
BASE_SIZE = atlas_hints.BASE_SIZE
REAL_SHA256 = atlas_hints.RECORDING_SHA256
FIELDS = [f"Field {chr(65 + i)}" for i in range(26)]
YEARS = (2010, 2021, 2025)
SYLLABLES = "ba ce di fo gu ka le mi no pu ra se ti vo zu".split()


def paper(number, title, field, year, citations=0):
    return {
        "id": f"W{number}",
        "title": title,
        "year": year,
        "doi": "",
        "authors": ["Ada Example"],
        "url": f"https://openalex.org/W{number}",
        "venue": "Research",
        "source": "OpenAlex",
        "field": field,
        "openAccess": None,
        "citations": citations,
        "references": [],
        "keywords": ["Science"],
    }


def write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
    content = path.read_bytes()
    manifest = {
        "file": path.name,
        "sha256": hashlib.sha256(content).hexdigest(),
        "totals": {"works": len(rows)},
    }
    path.with_suffix(".manifest.json").write_text(json.dumps(manifest))
    return manifest["sha256"]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Record a base run with the real tools, then append works to the export."""
    root = tmp_path_factory.mktemp("hints")
    rng = np.random.default_rng(5)
    words = ["".join(rng.choice(SYLLABLES, 3)) for _ in range(900)]
    rows = []
    for field in FIELDS:
        for year in YEARS:
            for _ in range(15):
                title = " ".join(rng.choice(words, 7, replace=False))
                rows.append(paper(len(rows) + 1, title, field, year))
    base, atlas = root / "extended.jsonl", root / "atlas.jsonl"
    sha256 = write(base, rows)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCHOLAR_CACHE_DIR", str(root / "cache"))
        # The recorded judgments of other works do not matter here.
        runs = [
            evaluator.evaluate(base, "test", True, name)
            for name in title_hints.BASELINES
        ]
        metadata = {key: runs[0][key] for key in title_hints.METADATA}
        assert metadata["sha256"] == sha256
        patch.setattr(title_hints, "METADATA", metadata)
        patch.setattr(atlas_hints, "BASE_SIZE", metadata["size"])
        content = title_hints.export(*runs).encode()
        recording = root / "hints.csv"
        recording.write_bytes(content)
        patch.setattr(title_hints, "RECORDING", recording)
        patch.setattr(
            atlas_hints, "RECORDING_SHA256", hashlib.sha256(content).hexdigest()
        )
        cases = list(csv.DictReader(io.StringIO(content.decode())))
        first = [row for row in cases if row["hybrid_rank"] == row["lexical_rank"] == "1"]
        # Three twins of targets, one of them only with the query words.
        added = [
            paper(9001, first[0]["title"], "Field A", 2020, citations=9),
            paper(9002, first[1]["title"], "Field A", 2020, citations=9),
            paper(9003, first[2]["query"], "Field A", 2020),
        ]
        added += [
            paper(9100 + i, " ".join(rng.choice(words, 7)), "Field B", 2020)
            for i in range(60)
        ]
        write(atlas, rows + added)
        for path in (base, atlas):
            build(path, generation(path))
        yield SimpleNamespace(root=root, base=base, atlas=atlas, rows=rows, patch=patch)


@pytest.fixture(scope="module")
def output(world):
    messages = []
    result = atlas_hints.evaluate(world.atlas, world.base, messages.append)
    return result, messages


def test_real_recording_is_unchanged_and_follows_the_protocol(monkeypatch):
    monkeypatch.setattr(atlas_hints, "RECORDING_SHA256", REAL_SHA256)
    assert RECORDED_SIZE == BASE_SIZE == 603095
    path = atlas_hints.Path(title_hints.__file__).with_suffix(".csv")
    cases, results = atlas_hints.load_recording(path.read_bytes())
    assert len(cases) == 780 and len({case.field for case in cases}) == 26
    assert [r.rank for r in results["hybrid"]].count(1) == 684
    with pytest.raises(ValueError, match="changed"):
        atlas_hints.load_recording(path.read_bytes() + b"\n")


def test_same_queries_are_compared_on_both_catalogs(world, output):
    result, messages = output
    assert result["queries"] == 780
    assert (result["base"]["size"], result["atlas"]["size"]) == (1170, 1233)
    assert result["base_ranks"] == "current code"
    assert result["current_code_against_recording"] == {
        name: {"different_rank": 0, "different_first_result": 0} for name in METHODS
    }
    for name in METHODS:
        part = result["base_to_atlas"][name]
        lost = part["lost_first_place_to"]
        assert part["gains"] + part["losses"] + part["ties"] == 780
        # Equal BM25 scores are ordered by citations in lexical search. Fusion
        # keeps the catalog order instead, so there an identical title loses.
        twins = 2 if name == "lexical" else 0
        assert lost["added_work"] >= 1 + twins and lost["same_title"] == twins
        assert lost["added_work"] + lost["base_work"] + lost["no_result"] == part["no_longer_first"]
        assert part["atlas"]["first"] == (
            part["base"]["first"] + part["became_first"] - part["no_longer_first"]
        )
        low, high = part["MRR@10_change_95pct"]
        assert low <= part["MRR@10_change"] <= high
        for group in ("fields", "periods"):
            for key in ("queries", "gains", "losses", "ties", "no_longer_first"):
                assert sum(g[name][key] for g in result[group].values()) == part[key]
    assert len(result["fields"]) == 26 and len(result["periods"]) == 3
    assert result["methods_on_atlas"]["lexical"]["queries"] == 780
    assert sum("minutes left" in text for text in messages) == 4


def test_ranks_equal_the_original_evaluator_on_the_atlas_index(world):
    """Ask both implementations the same recorded questions."""
    cases, recorded = atlas_hints.load_recording(title_hints.RECORDING.read_bytes())
    catalog = atlas_hints.open_catalog(world.atlas)
    results, _ = atlas_hints.run(catalog, cases[::20])
    index = Scholar(catalog.directory)
    control = Scholar(catalog.directory)
    control.vectors = evaluator._NoNeighbors(catalog.directory)
    for name, service, method in (
        ("lexical", index, "lexical"),
        ("no_neighbors", control, "hybrid"),
        ("hybrid", index, "hybrid"),
    ):
        assert results[name] == [
            evaluator.retrieve(service, case, method) for case in cases[::20]
        ]
    # Unknown words disable reranking in the control as well.
    mine = atlas_hints._NoNeighbors(catalog.directory)
    assert mine.similarities("zzzz") is None is control.vectors.similarities("zzzz")
    assert np.array_equal(mine.similarities(3), control.vectors.similarities(3))


def test_recorded_ranks_are_the_default_base(world, output):
    result = atlas_hints.evaluate(world.atlas)
    assert result["base_ranks"] == "recording"
    assert result["current_code_against_recording"] is None
    assert result["base_to_atlas"] == output[0]["base_to_atlas"]


def test_output_contains_no_titles_queries_or_ids(world, output):
    text = json.dumps(output[0])
    cases, _ = atlas_hints.load_recording(title_hints.RECORDING.read_bytes())
    assert not re.search(r"\bW\d+", text)
    assert not any(case.title in text or case.query in text for case in cases)


def result(rank, first="W1"):
    return evaluator.Result(rank, first, None)


def test_changes_are_counted_per_query():
    before = [result(r) for r in (1, 1, 2, None, None, 3, 10)]
    after = [result(r) for r in (1, 4, 1, None, 5, None, 10)]
    counts = compare(before, after)
    assert (counts["gains"], counts["losses"], counts["ties"]) == (2, 2, 3)
    assert counts["ties_outside_top_ten"] == 1
    assert (counts["became_first"], counts["no_longer_first"]) == (1, 1)
    assert (counts["entered_top_ten"], counts["left_top_ten"]) == (1, 1)
    assert (counts["base"]["top_ten"], counts["atlas"]["top_ten"]) == (5, 5)
    expected = (0 - 0.75 + 0.5 + 0 + 0.2 - 1 / 3 + 0) / 7
    assert counts["MRR@10_change"] == pytest.approx(expected)


@pytest.mark.parametrize("change", ["title", "field", "year", "id"])
def test_changed_targets_stop_the_run_with_counts_only(world, tmp_path, monkeypatch, change):
    cases, _ = atlas_hints.load_recording(title_hints.RECORDING.read_bytes())
    target = cases[0].target
    values = {"title": "Another title", "field": "Field Z", "year": 1700, "id": "W77777"}
    rows = [
        {**row, change: values[change]} if row["id"] == target else row
        for row in world.rows
    ]
    path = tmp_path / "atlas.jsonl"
    changed = write(path, rows)
    build(path, generation(path))
    with pytest.raises(ValueError, match="does not start with"):
        atlas_hints.open_catalog(path)
    monkeypatch.setitem(title_hints.METADATA, "sha256", changed)
    catalog = atlas_hints.open_catalog(path)
    with pytest.raises(ValueError, match="Targets differ") as caught:
        atlas_hints.check_targets(catalog.index, cases)
    name = {"year": "period", "id": "missing"}.get(change, change)
    assert f"'{name}': 1" in str(caught.value) and target not in str(caught.value)


def test_wrong_inputs_are_rejected_before_searching(world, tmp_path, monkeypatch):
    monkeypatch.setattr(evaluator, "retrieve", lambda *_: pytest.fail("searched"))
    with pytest.raises(ValueError, match="no additional works"):
        atlas_hints.evaluate(world.base)
    with pytest.raises(ValueError, match="not the recorded base"):
        atlas_hints.evaluate(world.atlas, world.atlas)
    manifest = world.atlas.with_suffix(".manifest.json")
    original = manifest.read_text()
    manifest.write_text(original.replace("1233", "1234"))
    try:
        with pytest.raises(ValueError, match="manifest"):
            atlas_hints.evaluate(world.atlas)
    finally:
        manifest.write_text(original)
    copy = tmp_path / "atlas.jsonl"
    copy.write_bytes(world.atlas.read_bytes())
    before = sorted((world.root / "cache").iterdir())
    monkeypatch.setattr(sys, "argv", ["atlas_hints", "--corpus", str(copy)])
    with pytest.raises(SystemExit) as caught:
        atlas_hints.main()
    assert caught.value.code == 2
    assert sorted((world.root / "cache").iterdir()) == before


@pytest.mark.parametrize("changed", ["scholar", "scholar_vectors", "base", "atlas", None])
@pytest.mark.parametrize("during", ["base", "atlas"])
def test_changes_during_the_run_discard_it(world, tmp_path, monkeypatch, changed, during):
    files = {"base": world.base, "atlas": world.atlas}
    for module in (scholar, scholar_vectors):
        name = module.__name__.rpartition(".")[2]
        files[name] = tmp_path / f"{name}.py"
        shutil.copy(module.__file__, files[name])
        monkeypatch.setattr(module, "__file__", str(files[name]))
    expected = atlas_hints.ranker_sha256()
    _, recorded = atlas_hints.load_recording(title_hints.RECORDING.read_bytes())
    searched = []

    def run(catalog, cases, log):
        searched.append("base" if catalog.works == atlas_hints.BASE_SIZE else "atlas")
        if searched[-1] == during and changed in ("base", "atlas"):
            os.utime(files[changed], ns=(0, 0))
        elif searched[-1] == during and changed:
            files[changed].write_text("# Edited")
        return recorded, {}

    monkeypatch.setattr(atlas_hints, "run", run)
    times = {path: path.stat() for path in (world.base, world.atlas)}
    try:
        if changed is None:
            result = atlas_hints.evaluate(world.atlas, world.base)
            assert result["ranker_sha256"] == expected
        else:
            with pytest.raises(ValueError, match="during the run"):
                atlas_hints.evaluate(world.atlas, world.base)
    finally:
        for path, info in times.items():
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    # A change in the first half also saves the long second half.
    assert searched == (["base"] if changed and during == "base" else ["base", "atlas"])


@pytest.mark.parametrize(
    "damage", ["papers.db", "filters-v2.npz", "documents.npy", "cut", "rows", "terms"]
)
def test_incomplete_indexes_are_rejected(world, tmp_path, monkeypatch, damage):
    source = atlas_hints.find_prepared(generation(world.atlas))
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path))
    directory = tmp_path / source.name
    shutil.copytree(source, directory)
    assert atlas_hints.open_catalog(world.atlas).directory == directory
    if damage == "cut":
        os.truncate(directory / "papers.db", 8192)
    elif damage in ("rows", "terms"):
        path = directory / {"rows": "documents.npy", "terms": "terms.npy"}[damage]
        shorter = np.load(path)[:-1]
        path.unlink()
        np.save(path, shorter)
    else:
        (directory / damage).unlink()
    before = sorted(directory.iterdir())
    with pytest.raises(ValueError, match=r"atlas\.jsonl"):
        atlas_hints.open_catalog(world.atlas)
    assert sorted(directory.iterdir()) == before
