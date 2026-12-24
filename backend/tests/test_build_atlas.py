"""Check the larger build with synthetic files and compare it with the smaller one."""

import hashlib
import json
import sys

import pytest
from test_rag_corpus import prose, record

from scripts import audit_corpus
from scripts import build_atlas as atlas
from scripts import build_rag_corpus as rag
from scripts import extend_snapshot as snapshot


def source(number, topic, **changes):
    """Return a row that qualifies for both the catalog and the abstract corpus."""
    return record(
        number,
        topic,
        location={"source": {"type": "journal", "display_name": "Example Journal"}},
    ) | {
        "title": f"A model of {topic}",
        "publication_year": 2024,
        "cited_by_count": 0,
        "referenced_works": ["https://openalex.org/W1"],
        "open_access": {"is_oa": True},
        "authorships": [{"author": {"display_name": "Example Author"}}],
        "primary_topic": {
            "display_name": "Structures",
            "field": {"display_name": "Engineering"},
            "subfield": {"display_name": "Design"},
        },
        **changes,
    }


FILES = (
    [source(1, "bridges"), source(20, "glaciers")],
    [
        source(3, "libraries"),
        source(4, "rivers", doi="https://doi.org/10.1234/example.20"),
        source(5, "markets", abstract_inverted_index='{"gap":[1]}'),
        source(6, "forests"),
        source(7, "bridges", publication_year=2023),
    ],
    [
        source(10, "libraries", title="More libraries for this model"),
        source(11, "forests", publication_year=2020, language="de"),
        source(12, "harbours", publication_year=1999, type="review"),
    ],
)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Create the API base, one built-in file and two additional pins."""
    duckdb = pytest.importorskip("duckdb")
    row = source(1, "bridges")
    base = tmp_path / "works.jsonl"
    base.write_text(json.dumps(snapshot.api.normalize(row)) + "\n", "utf-8")
    base.with_suffix(".manifest.json").write_text(
        json.dumps(
            {
                "file": base.name,
                "source": "https://api.openalex.org/works",
                "sha256": hashlib.sha256(base.read_bytes()).hexdigest(),
                "totals": {"works": 1},
                "first_download": "2026-12-01",
                "last_download": "2026-12-01",
            }
        )
    )
    cache = tmp_path / "cache"
    cache.mkdir()
    shards = []
    for part, rows in enumerate(FILES):
        raw = tmp_path / "rows.json"
        raw.write_text(json.dumps(rows), "utf-8")
        parquet = cache / f"2026-10-14-{part:04}.parquet"
        with duckdb.connect() as db:
            db.execute(
                "COPY (SELECT * REPLACE (abstract_inverted_index::VARCHAR AS abstract_inverted_index)"
                f" FROM read_json('{raw}')) TO '{parquet}' (FORMAT parquet)"
            )
        content = parquet.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        shards.append(snapshot.Shard("2026-10-14", f"{part:04}", len(content), digest))
    monkeypatch.setattr(snapshot, "SHARDS", tuple(shards[:1]))
    monkeypatch.setattr(snapshot, "urlopen", lambda *a, **k: pytest.fail("network"))
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps([vars(shard) for shard in shards[1:]]), "utf-8")
    return tmp_path, cache, pins, tuple(shards)


def test_catalog_extends_the_existing_export_without_changing_it(workspace):
    """The larger export starts with the smaller one and passes the same audit."""
    data, cache, pins, _ = workspace
    snapshot.extend(data, cache)
    names = ("works", "extended")
    before = {
        path: path.read_bytes()
        for name in names
        for path in (data / f"{name}.jsonl", data / f"{name}.manifest.json")
    }
    summary = atlas.build_catalog(data, cache, pins)
    target = data / "atlas.jsonl"
    content = target.read_bytes(), target.with_suffix(".manifest.json").read_bytes()
    assert content[0].startswith((data / "extended.jsonl").read_bytes())
    works = [json.loads(line) for line in content[0].splitlines()]
    ids = [work["id"] for work in works]
    assert ids == [f"W{n}" for n in (1, 20, 3, 5, 6, 7, 10, 11, 12)]
    assert summary["file"] == "atlas.jsonl" and summary["totals"]["duplicates"] == 2

    with pytest.raises(FileExistsError, match="--replace"):
        atlas.build_catalog(data, cache, pins)
    atlas.build_catalog(data, cache, pins, replace=True)
    manifest = target.with_suffix(".manifest.json")
    assert (target.read_bytes(), manifest.read_bytes()) == content
    assert {path: path.read_bytes() for path in before} == before

    report = audit_corpus.audit(target)
    assert report["totals"]["works"] == 9 and report["totals"]["local_links"] == 8
    damaged = json.loads(content[1])
    damaged["base"]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(damaged), "utf-8")
    with pytest.raises(ValueError, match="snapshot base SHA-256"):
        audit_corpus.audit(target)
    damaged = json.loads(content[1])
    damaged["snapshot"]["shards"][-1]["received"] += 1
    manifest.write_text(json.dumps(damaged), "utf-8")
    with pytest.raises(ValueError, match="input rows"):
        audit_corpus.audit(target)


def test_abstracts_match_the_smaller_builder(workspace, monkeypatch):
    """Disk spooling and small batches do not change a decision or an aggregate."""
    data, cache, pins, shards = workspace
    monkeypatch.setattr(atlas, "BATCH", 2)
    with pytest.raises(FileNotFoundError):
        atlas.build_abstracts(data, cache, pins, data / "early.json")
    atlas.build_catalog(data, cache, pins)
    report = data / "reports/atlas.json"
    summary = atlas.build_abstracts(data, cache, pins, report)
    corpus = data / "rag/atlas.jsonl"
    first = corpus.read_bytes(), report.read_bytes()
    documents = [json.loads(line) for line in first[0].splitlines()]
    # W3 and W10 share an abstract across files. W1 and W7 do too.
    assert [item["id"] for item in documents] == ["W6", "W12", "W20"]
    assert summary["duplicates_removed"] == {"shared_abstract": 4}
    assert summary["rejected"] == {"invalid_positions": 1}
    assert summary["funnel"]["in_atlas_catalog"] == 8
    assert documents[0]["text"] == prose("forests")
    assert b"baseline" not in first[1]
    assert not list(cache.glob("*.tmp")) and not list(corpus.parent.glob("*.tmp"))

    with pytest.raises(FileExistsError, match="--replace"):
        atlas.build_abstracts(data, cache, pins, report)
    atlas.build_abstracts(data, cache, pins, report, replace=True)
    assert (corpus.read_bytes(), report.read_bytes()) == first

    monkeypatch.setattr(snapshot, "SHARDS", shards)
    snapshot.extend(data, cache)
    reference = rag.build(data, cache, data / "reports/reference.json")
    assert (data / "rag/abstracts.jsonl").read_bytes() == first[0]
    reference["funnel"]["in_atlas_catalog"] = reference["funnel"].pop(
        "in_extended_catalog"
    )
    assert summary | {"file": ""} == reference | {"file": ""}


def test_damaged_catalog_never_replaces_the_corpus(workspace):
    """A late checksum failure leaves previous outputs and no temporary files."""
    data, cache, pins, _ = workspace
    atlas.build_catalog(data, cache, pins)
    report = data / "report.json"
    atlas.build_abstracts(data, cache, pins, report)
    corpus = data / "rag/atlas.jsonl"
    before = corpus.read_bytes(), report.read_bytes()
    with (data / "atlas.jsonl").open("ab") as target:
        target.write(b"{}\n")
    with pytest.raises(ValueError, match="manifest"):
        atlas.build_abstracts(data, cache, pins, report, replace=True)
    assert (corpus.read_bytes(), report.read_bytes()) == before
    assert not list(cache.glob("*.tmp"))

    rows = json.loads(pins.read_text("utf-8"))
    pins.write_text(json.dumps(rows[:1]), "utf-8")
    with pytest.raises(ValueError, match="different pins"):
        atlas.build_abstracts(data, cache, pins, report, replace=True)


def test_repeated_candidates_keep_the_first_file(workspace, monkeypatch, tmp_path):
    """A work repeated across files counts once."""
    _, cache, _, shards = workspace
    path = cache / shards[0].name
    with (tmp_path / "spool").open("w+b") as stream:
        rows = atlas._Spool(stream)
        funnel, repeated = atlas._collect([(shards[0], path)] * 2, rows)
        assert (repeated, funnel["input"]) == (2, 4)
        assert [row["id"][21:] for row in rows] == ["W1", "W20"]


@pytest.mark.parametrize(
    "change",
    [
        {"date": "../2026"},
        {"date": "2026-10-14\n"},
        {"part": "../01"},
        {"part": 1},
        {"sha256": "A" * 64},
        {"size": True},
        {"size": 0},
        {"extra": 1},
        None,
    ],
)
def test_invalid_pins_fail_before_any_file_access(workspace, change):
    """Pins are strict because they define cache paths and downloads."""
    _, _, pins, _ = workspace
    rows = json.loads(pins.read_text("utf-8"))
    pins.write_text(json.dumps([rows[0] | change] if change else []), "utf-8")
    with pytest.raises(ValueError, match="pin"):
        atlas.load_pins(pins)


def test_pins_must_not_repeat_a_file(workspace):
    """Repeated names or contents would distort the counts."""
    _, _, pins, shards = workspace
    first, second = map(vars, shards[1:])
    for rows in (
        [vars(shards[0])],
        [first, first],
        [first, second | {"sha256": first["sha256"]}],
    ):
        pins.write_text(json.dumps(rows), "utf-8")
        with pytest.raises(ValueError, match="repeats"):
            atlas.load_pins(pins)


def test_cli_stays_offline_and_lists_missing_files(workspace, monkeypatch, capsys):
    """Missing files stop the build before hashing, without a download."""
    data, cache, pins, shards = workspace
    (cache / shards[2].name).unlink()
    options = ["--data-dir", data, "--cache-dir", cache, "--pins", pins]
    monkeypatch.setattr(sys, "argv", ["build_atlas.py", "catalog", *map(str, options)])
    monkeypatch.setattr(snapshot, "prepare", lambda *a: pytest.fail("hashed"))
    with pytest.raises(SystemExit) as error:
        atlas.main()
    assert error.value.code == 1
    assert shards[2].name in capsys.readouterr().err
    assert not (data / "atlas.jsonl").exists()
