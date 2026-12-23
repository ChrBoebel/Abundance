"""Verify the frozen supplement against synthetic Parquet without network access."""

import hashlib
import io
import json

import pytest

from scripts import audit_corpus
from scripts import extend_snapshot as snapshot


def shard_for(content, part="0000"):
    return snapshot.Shard(
        "2026-10-14", part, len(content), hashlib.sha256(content).hexdigest()
    )


def test_offline_cache_never_downloads_and_rejects_tampering(tmp_path, monkeypatch):
    shard = shard_for(b"data")
    monkeypatch.setattr(snapshot, "urlopen", lambda *a, **k: pytest.fail("network"))
    with pytest.raises(FileNotFoundError, match="--download"):
        snapshot.prepare(tmp_path, shard, False)
    (tmp_path / shard.name).write_bytes(b"oops")
    with pytest.raises(ValueError, match="SHA-256"):
        snapshot.prepare(tmp_path, shard, False)


def test_download_verifies_before_publishing_and_reuses_cache(tmp_path, monkeypatch):
    shard = shard_for(b"data")
    calls = []

    def fetch(url, timeout):
        calls.append(url)
        return io.BytesIO(b"data" if len(calls) == 2 else b"bad")

    monkeypatch.setattr(snapshot, "urlopen", fetch)
    with pytest.raises(ValueError, match="SHA-256"):
        snapshot.prepare(tmp_path, shard, True)
    assert not list(tmp_path.iterdir())
    for _ in range(2):
        assert snapshot.prepare(tmp_path, shard, True).read_bytes() == b"data"
    assert calls == [shard.url, shard.url]
    assert f"/resolve/{snapshot.REVISION}/" in calls[0]


def test_extend_filters_deduplicates_and_preserves_base(tmp_path, monkeypatch):
    duckdb = pytest.importorskip("duckdb")
    row = {
        "id": "https://openalex.org/W1",
        "title": "Energy storage",
        "doi": "https://doi.org/10.1234/MAIN",
        "publication_year": 2024,
        "primary_topic": {
            "display_name": "Batteries",
            "field": {"display_name": "Energy"},
            "subfield": {"display_name": "Storage"},
        },
        "primary_location": {"source": {"display_name": "Energy research"}},
        "authorships": [{"author": {"display_name": "Research Group"}}],
        "referenced_works": ["https://openalex.org/W1"],
        "open_access": {"is_oa": False},
        "cited_by_count": 0,
        "type": "article",
        "language": "de",
        "is_xpac": False,
        "is_retracted": False,
        "is_paratext": False,
        "abstract_inverted_index": "excluded",
    }
    base = tmp_path / "works.jsonl"
    original = json.dumps(snapshot.api.normalize(row)).encode() + b"\n"
    base.write_bytes(original)
    base.with_suffix(".manifest.json").write_text(
        json.dumps(
            {
                "file": base.name,
                "source": "https://api.openalex.org/works",
                "sha256": hashlib.sha256(original).hexdigest(),
                "totals": {"works": 1},
                "first_download": "2026-12-01",
                "last_download": "2026-12-01",
            }
        )
    )
    second = dict(row, id="W2", doi=None, title="<i>Cooling</i> batteries")
    variants = [
        dict(second, id="W1"),  # ID collision with base
        dict(row, id="W3", doi="10.1234/main"),  # DOI collision with base
        dict(second, is_xpac=True),
        dict(second, is_retracted=True),
        dict(second, is_retracted=None),
        dict(second, is_paratext=True),
        dict(second, publication_year=2027),
        dict(second, type="dataset"),
        dict(second, primary_topic=None),
        dict(second, primary_location=None),
        dict(second, authorships=[]),
        dict(second, authorships=[{"author": {"display_name": "Unknown"}}]),
        dict(second, title="RETRACTED: Study"),
        dict(second, title="Untitled"),
        second,
    ]
    shards = []
    for part, rows in [("0001", variants), ("0002", [second, dict(second, id="W4")])]:
        data = tmp_path / "source.json"
        data.write_text(json.dumps(rows))
        parquet = tmp_path / f"2026-10-14-{part}.parquet"
        duckdb.read_json(str(data)).write_parquet(str(parquet))
        shards.append(shard_for(parquet.read_bytes(), part))
    monkeypatch.setattr(snapshot, "SHARDS", shards)
    monkeypatch.setattr(snapshot, "urlopen", lambda *a, **k: pytest.fail("network"))
    snapshot.extend(tmp_path, tmp_path)
    target = tmp_path / "extended.jsonl"
    exported = target.read_bytes()
    assert base.read_bytes() == original and exported.startswith(original)
    assert b"excluded" not in exported
    works = [json.loads(line) for line in exported.splitlines()]
    assert [w["id"] for w in works] == ["W1", "W2", "W4"]
    assert works[1]["title"] == "Cooling batteries"
    assert works[1]["references"] == ["W1"]
    report = audit_corpus.audit(target)
    assert report["totals"]["local_links"] == 2
    assert report["totals"]["uncited"] == 3
    manifest = target.with_suffix(".manifest.json")
    previous = manifest.read_bytes()
    summary = json.loads(previous)
    assert summary["totals"]["added"] == 2
    assert summary["totals"]["duplicates"] == 3
    assert summary["totals"]["filtered"] == 9
    assert summary["totals"]["invalid"] == 3
    assert summary["snapshot"]["languages"] == {"de": 2}
    summary["base"]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="snapshot base SHA-256"):
        audit_corpus.audit(target)
    summary["snapshot"]["shards"][0]["received"] += 1
    manifest.write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="snapshot mismatch: input rows"):
        audit_corpus.audit(target)
    snapshot.extend(tmp_path, tmp_path)
    assert target.read_bytes() == exported and manifest.read_bytes() == previous
    base.write_bytes(original.replace(b"Energy", b"Altered"))
    with pytest.raises(ValueError, match="manifest"):
        snapshot.extend(tmp_path, tmp_path)
    assert target.read_bytes() == exported and manifest.read_bytes() == previous
