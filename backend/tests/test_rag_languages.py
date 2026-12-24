"""Check the title measurement by language with invented works and a fake encoder."""

import json
from hashlib import sha256
from types import SimpleNamespace

import pytest
from test_rag_retrieval import FakeEncoder, document, exclude

from abundance_research.adapters import passage_vectors
from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from evals import rag_languages as diagnostic
from scripts import build_atlas as atlas

WORKS = {
    "atlas.jsonl": [
        document("W1", "Copper lattice", "The copper lattice bends under load."),
        document("W9", "Unused heading", "This work has a larger hash and is no query."),
    ],
    # Only the fake encoder connects this title with its abstract.
    "atlas-de.jsonl": [document("W2", "Leuchtendes gas", "Plasma sendet sichtbares Licht aus.")],
    "atlas-pt-es.jsonl": [
        document("W3", "Puente plegado", "La celulosa fue doblada."),
        # The Portuguese title has no match, and this abstract answers the Spanish one.
        document("W4", "Outro assunto", "Um puente plegado foi citado."),
    ],
}
LABELS = {"W3": "es", "W4": "pt"}


def outcome(first, five, other, empty):
    return {"hit@1": first, "hit@5": five, "other_only": other, "empty": empty}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Write the parts, their reports, the combined file, its vectors and the labels."""
    duckdb = pytest.importorskip("duckdb")
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    monkeypatch.setattr(passage_vectors, "_encoder", FakeEncoder)
    monkeypatch.setattr(diagnostic, "PER_LANGUAGE", 1)
    rag, quality, parquet = tmp_path / "rag", tmp_path / "quality", tmp_path / "part.parquet"
    rag.mkdir()
    quality.mkdir()
    with duckdb.connect() as db:
        db.execute("CREATE TABLE t (id VARCHAR, language VARCHAR)")
        rows = [(f"https://openalex.org/{key}", label) for key, label in LABELS.items()]
        db.executemany("INSERT INTO t VALUES (?, ?)", rows)
        db.execute(f"COPY t TO '{parquet}' (FORMAT parquet)")
    # The checks of the pinned files have their own tests.
    shard = SimpleNamespace(name=parquet.name, sha256="pin")
    monkeypatch.setattr(atlas, "load_pins", lambda path: (shard,))
    monkeypatch.setattr(atlas, "_prepare", lambda *_: [(shard, parquet)])
    combined = b""
    for file, works in WORKS.items():
        content = "".join(json.dumps(work) + "\n" for work in works).encode()
        combined += content
        (rag / file).write_bytes(content)
        report = {
            "sha256": sha256(content).hexdigest(),
            "documents": len(works),
            "inputs": {"shards": {shard.name: shard.sha256}},
            "languages": {"pt": {"documents": 1}, "es": {"documents": 1}},
        }
        (quality / f"rag-{file.removesuffix('.jsonl')}.json").write_text(json.dumps(report))
    (rag / diagnostic.COMBINED).write_bytes(combined)
    source = LocalCorpusEvidenceSource(rag / diagnostic.COMBINED)
    version = source.observability_artifacts("")[0].version
    vectors = passage_vectors.build_vectors(source._index(), version, encoder=FakeEncoder())
    options = ["--data-dir", tmp_path, "--cache-dir", tmp_path, "--reports", quality]
    return SimpleNamespace(rag=rag, vectors=vectors, options=[str(value) for value in options])


def test_every_language_is_counted_on_its_own(workspace, capsys):
    assert diagnostic.main(workspace.options) == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    found, lost = outcome(1, 1, 0, 0), outcome(0, 0, 0, 1)
    assert result["languages"] == {
        "en": {"queries": 1, "lexical": found, "combined": found},
        "de": {"queries": 1, "lexical": lost, "combined": found},
        "es": {"queries": 1, "lexical": outcome(0, 0, 1, 0), "combined": outcome(0, 0, 1, 0)},
        "pt": {"queries": 1, "lexical": lost, "combined": lost},
    }
    assert "overall" not in output and result["limit"] == 5
    assert result["versions"]["local-corpus-vectors"] == passage_vectors.VERSION
    private = [str(workspace.rag.parent)]
    private += [f'"{w["id"]}"' for works in WORKS.values() for w in works]
    private += [w[key] for works in WORKS.values() for w in works for key in ("title", "text")]
    assert not [value for value in private if value in output]


@pytest.fixture
def damaged(monkeypatch):
    """Damage the English target before the workspace is written."""
    first, *others = WORKS["atlas.jsonl"]
    work = first | {"text": "The copper lattice bends \ufffe under load."}
    monkeypatch.setitem(WORKS, "atlas.jsonl", [work, *others])
    return work


def test_excluded_targets_are_counted_by_language(damaged, workspace, monkeypatch, capsys):
    assert diagnostic.main(workspace.options) == 0
    before = json.loads(capsys.readouterr().out)
    assert "excluded_targets" not in json.dumps(before)

    exclude(monkeypatch, workspace.rag / diagnostic.COMBINED, damaged)
    assert diagnostic.main(workspace.options) == 0
    result = json.loads(capsys.readouterr().out)
    lost = outcome(0, 0, 0, 1)
    english = {"queries": 1, "excluded_targets": 1, "lexical": lost, "combined": lost}
    assert result["languages"].pop("en") == english
    # The other languages keep all their counts.
    del before["languages"]["en"]
    assert result["languages"] == {
        name: part | {"excluded_targets": 0} for name, part in before["languages"].items()
    }
    assert "overall" not in result
    assert "local-corpus-text-exclusions" in result["versions"]


def test_selection_takes_the_smallest_id_hashes(monkeypatch):
    monkeypatch.setattr(diagnostic, "PER_LANGUAGE", 5)
    works = [(f"W{i}", f"Full title {i}") for i in range(40)]
    cases = diagnostic.select("de", reversed(works))
    expected = sorted(works, key=lambda work: sha256(work[0].encode()).hexdigest())[:5]
    assert cases == [("de", *work) for work in expected]
    with pytest.raises(ValueError, match="Fewer than 5 works for de"):
        diagnostic.select("de", works[:4])


def damage(workspace, monkeypatch, kind):
    combined = workspace.rag / diagnostic.COMBINED
    parts = [(workspace.rag / file).read_bytes() for file in WORKS]
    if kind == "order":
        combined.write_bytes(parts[1] + parts[0] + parts[2])
    elif kind == "part":
        # Both files change together, so only the build report can tell.
        changed = parts[0].replace(b"bends", b"broke")
        (workspace.rag / "atlas.jsonl").write_bytes(changed)
        combined.write_bytes(changed + parts[1] + parts[2])
        source = LocalCorpusEvidenceSource(combined)
        version = source.observability_artifacts("")[0].version
        passage_vectors.build_vectors(source._index(), version, encoder=FakeEncoder())
    elif kind == "combined":
        combined.unlink()
    elif kind == "single":
        (workspace.rag / "atlas-de.jsonl").unlink()
    elif kind == "vectors":
        workspace.vectors.unlink()
    else:
        monkeypatch.setattr(passage_vectors.PassageVectors, "search", lambda *_, **__: None)


@pytest.mark.parametrize(
    ("kind", "message"),
    [
        ("order", "three verified files in order"),
        ("part", "does not match its build report"),
        ("combined", "missing or invalid"),
        ("single", "No such file"),
        ("vectors", "No usable vectors"),
        ("encoding", "fell back to words"),
    ],
)
def test_no_result_without_verified_files_and_vectors(
    workspace, monkeypatch, capsys, kind, message
):
    damage(workspace, monkeypatch, kind)
    assert diagnostic.main(workspace.options) == 1
    output = capsys.readouterr()
    assert output.out == "" and message in output.err
    assert str(workspace.rag.parent) not in output.err
