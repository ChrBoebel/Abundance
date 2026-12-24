"""Test deterministic quota selection and the shipped offline catalog."""

import hashlib
import json
import lzma
from pathlib import Path

import pytest

from abundance_research.scholar_index import build, corpus, generation
from scripts import audit_corpus, build_catalog
from scripts.build_catalog import Candidate

DATA = Path(__file__).parents[1] / "data"
CATALOG = DATA / "catalog.jsonl.xz"


def test_release_quota_coverage_and_sample_retention():
    report = audit_corpus.audit(CATALOG)
    assert report["totals"]["works"] == 26000
    assert report["totals"]["local_links"] == 203944
    assert report["totals"]["uncited"] == 1572
    assert report["isolated"] == 2624
    with (DATA / "sample.jsonl").open("rb") as stream:
        seeds = {row["id"]: row for row in map(json.loads, stream)}
    assert len(seeds) == 1008
    manifest = json.loads((DATA / "catalog.manifest.json").read_bytes())
    assert (
        manifest["inputs"]["sample.jsonl"]
        == hashlib.sha256((DATA / "sample.jsonl").read_bytes()).hexdigest()
    )
    assert manifest["per_field"] == build_catalog.QUOTAS
    ids: set[str] = set()
    linked: set[str] = set()
    retained = {}
    with lzma.open(CATALOG) as stream:
        for record in map(json.loads, stream):
            key = record["id"]
            ids.add(key)
            if record["references"]:
                linked.add(key)
                linked.update(record["references"])
            if key in seeds:
                retained[key] = record
    assert len(seeds.keys() - linked) == 27
    assert seeds.keys() == retained.keys()
    for key, row in seeds.items():
        local = [ref for ref in row["references"] if ref in ids]
        assert retained[key] == {**row, "references": local}


def test_quota_selection_order_and_shortfalls():
    candidates = [
        Candidate(b"c", "W3", 9, 0, True),
        Candidate(b"a", "W1", 0, 0, True),
        Candidate(b"f", "W6", 0, 0, False),
        Candidate(b"b", "W2", 0, 0, False),
        Candidate(b"d", "W4", 1, 0, False),
        Candidate(b"e", "W5", 0, 1, False),
    ]

    def select(limit, rows=candidates):
        return build_catalog.select_group(rows, {"W6"}, {"W5"}, limit, 1)

    # First by hash in each DOI group, required sample, one citer, most cited.
    assert select(3) == {"W1", "W2", "W6"}
    assert select(4) == {"W1", "W2", "W6", "W5"}
    assert select(5) == select(5, candidates[::-1]) == {"W1", "W2", "W6", "W5", "W3"}
    for size in (2, 7):
        with pytest.raises(ValueError, match="quota"):
            select(size)
    with pytest.raises(ValueError, match="DOI status"):
        select(1, candidates[:1])


def test_select_validates_both_inputs_before_publication(tmp_path):
    seed = tmp_path / "sample.jsonl"
    row = {"id": "W1", "references": [], "field": "Energy", "year": 2000, "doi": ""}
    seed.write_text(json.dumps(row))
    source = tmp_path / "full.jsonl"
    source.write_bytes(seed.read_bytes())
    with pytest.raises(ValueError, match="checksum"):
        build_catalog.select(seed, source, "bad")
    with pytest.raises(ValueError, match="changed"):
        build_catalog.project(source, "bad", {"W1"}, tmp_path / "filtered.xz")
    source.write_text(json.dumps(dict(row, year=2020)))
    with pytest.raises(ValueError, match="differs"):
        build_catalog.select(seed, source, "bad")


def test_catalog_is_automatic_only_without_a_local_import(monkeypatch, tmp_path):
    monkeypatch.delenv("SCHOLAR_DATASET", raising=False)
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / CATALOG.name
    path.write_bytes(b"damaged")
    assert corpus(tmp_path) == path
    with pytest.raises(lzma.LZMAError):
        build(path, generation(path))
    assert not (tmp_path / "cache" / generation(path)).exists()
    (tmp_path / "works.jsonl").touch()
    assert corpus(tmp_path).name == "works.jsonl"
    (tmp_path / "extended.jsonl").touch()
    assert corpus(tmp_path).name == "extended.jsonl"
    monkeypatch.setenv("SCHOLAR_DATASET", "catalog")
    assert corpus(tmp_path) == path
    monkeypatch.setenv("SCHOLAR_DATASET", "sample")
    assert corpus(tmp_path).name == "sample.jsonl"


def test_compact_manifest_cannot_describe_a_different_quota(tmp_path):
    path = tmp_path / CATALOG.name
    path.write_bytes(CATALOG.read_bytes())
    manifest = json.loads((DATA / "catalog.manifest.json").read_bytes())
    manifest["per_field"]["1800-2019"] += 1
    (tmp_path / "catalog.manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="field quota mismatch"):
        audit_corpus.audit(path)
