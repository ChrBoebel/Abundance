"""Check the language measurement with a fake detector and invented records."""

import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from evals import corpus_languages as languages
from scripts import extend_snapshot as snapshot

SECRET = "Private text"


class Refused(Exception):
    pass


def detect(text, *, isPlainText):
    """Read the answer from the text, such as `pt 95 en 4 yes`."""
    assert isPlainText is True
    if "refuse" in text:
        raise Refused(text)
    first, percent, second, rest, reliable = text.split()[:5]
    return reliable == "yes", len(text), (
        ("FIRST", first, int(percent), 1.0),
        ("SECOND", second, int(rest), 1.0),
        ("Unknown", "un", 0, 0.0),
    )


ANSWERS = {
    "atlas.jsonl": {"W1": "en 99 un 0 yes", "W2": "en 89 fr 10 yes", "W3": "refuse"},
    "atlas-de.jsonl": {"W4": "de 90 en 9 yes"},
    # The numeric order of the file does not follow the languages.
    "atlas-pt-es.jsonl": {
        "W5": "es 98 pt 1 yes", "W6": "pt 97 un 2 yes", "W7": "gl 60 pt 39 yes", "W8": "un 0 un 0 no",
    },
}
LABELS = {"W5": "es", "W6": "pt", "W7": "es", "W8": "pt"}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Write three corpora with reports and two small pinned files."""
    duckdb = pytest.importorskip("duckdb")
    monkeypatch.setitem(
        sys.modules,
        "pycld2",
        SimpleNamespace(detect=detect, error=Refused, __version__="0.42", VERSION="V2.0"),
    )
    cache, quality, rag = (tmp_path / name for name in ("cache", "quality", "rag"))
    for folder in (cache, quality, rag):
        folder.mkdir()
    # Other rows of the snapshot have any label or none.
    parts = [[*LABELS.items()][:2] + [("W90", None)], [*LABELS.items()][2:] + [("W1", "en")]]

    def pin(parts):
        shards = []
        for number, rows in enumerate(parts):
            path = cache / f"2026-10-14-{number:04}.parquet"
            path.unlink(missing_ok=True)
            with duckdb.connect() as db:
                db.execute("CREATE TABLE t (id VARCHAR, language VARCHAR)")
                db.executemany(
                    "INSERT INTO t VALUES (?, ?)", [(f"https://openalex.org/{k}", v) for k, v in rows]
                )
                db.execute(f"COPY t TO '{path}' (FORMAT parquet)")
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            shards.append(snapshot.Shard("2026-10-14", f"{number:04}", len(content), digest))
        monkeypatch.setattr(snapshot, "SHARDS", tuple(shards[:1]))
        (tmp_path / "pins.json").write_text(json.dumps([vars(s) for s in shards[1:]]), "utf-8")
        for file, answers in ANSWERS.items():
            content = "".join(
                json.dumps({"id": key, "title": SECRET, "text": f"{text} {SECRET}"}) + "\n"
                for key, text in answers.items()
            ).encode()
            (rag / file).write_bytes(content)
            report = {
                "sha256": hashlib.sha256(content).hexdigest(),
                "documents": len(answers),
                "inputs": {"shards": {s.name: s.sha256 for s in shards}},
                "languages": {"pt": {"documents": 2}, "es": {"documents": 2}},
            }
            (quality / f"rag-{file.removesuffix('.jsonl')}.json").write_text(json.dumps(report))

    pin(parts)
    return SimpleNamespace(
        arguments=(tmp_path, cache, tmp_path / "pins.json", quality), parts=parts, pin=pin
    )


def test_counts_follow_the_original_labels(workspace, monkeypatch):
    monkeypatch.setattr(languages, "BATCH", 2)
    result = languages.evaluate(*workspace.arguments)
    keys = (
        "documents", "without_finding", "unexpected", "unreliable",
        "largest_below_90_percent", "second_from_10_percent", "failed",
    )
    table = {
        code: tuple(part[key] for key in keys) for code, part in result["languages"].items()
    }
    # Exactly 90 and 9 percent are no finding, 89 and 10 percent are two.
    assert table == {
        "en": (3, 1, 0, 0, 1, 1, 1),
        "de": (1, 1, 0, 0, 0, 0, 0),
        "es": (2, 1, 1, 0, 1, 1, 0),
        "pt": (2, 1, 1, 1, 1, 0, 0),
    }
    assert result["languages"]["es"]["largest_language"] == {"es": 1, "gl": 1}
    assert result["languages"]["es"]["second_language"] == {"pt": 1}
    assert result["languages"]["pt"]["largest_language"] == {"pt": 1, "un": 1}
    assert result["documents"] == 8 and result["snapshot"]["files"] == 2
    assert result["versions"]["pycld2"] == "0.42"
    data, cache, pins, quality = workspace.arguments
    assert languages.evaluate(data, cache, pins, quality, workers=2) == result


def test_output_holds_no_text_id_or_path(workspace, monkeypatch, capsys):
    data, cache, pins, reports = map(str, workspace.arguments)
    options = ["--data-dir", data, "--cache-dir", cache, "--pins", pins, "--reports", reports]
    monkeypatch.setattr(sys, "argv", ["corpus_languages", *options])
    before = {path for path in workspace.arguments[0].rglob("*")}
    languages.main()
    text = capsys.readouterr().out
    assert json.loads(text)["schema_version"] == 1
    assert SECRET not in text and data not in text and '"W' not in text
    assert {path for path in workspace.arguments[0].rglob("*")} == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda a, b: [a, [*b, ("W5", "es")]], "exactly one row"),
        (lambda a, b: [a[1:], b], "exactly one row"),
        (lambda a, b: [[("W5", "pt"), *a[1:]], b], "do not match the counts"),
        (lambda a, b: [[("W5", None), *a[1:]], b], "do not match the counts"),
    ],
)
def test_every_id_needs_one_matching_label(workspace, change, message):
    workspace.pin(change(*workspace.parts))
    with pytest.raises(ValueError, match=message):
        languages.evaluate(*workspace.arguments)


def test_changed_inputs_and_missing_packages_stop_the_run(workspace, monkeypatch):
    data, cache, _, quality = workspace.arguments
    corpus = data / "rag/atlas-de.jsonl"
    content = corpus.read_bytes()
    corpus.write_bytes(content.replace(b"de 90", b"de 91"))
    with pytest.raises(ValueError, match="atlas-de.jsonl does not match"):
        languages.evaluate(*workspace.arguments)
    corpus.write_bytes(content)

    report = quality / "rag-atlas.json"
    original = report.read_text()
    report.write_text(json.dumps(json.loads(original) | {"inputs": {"shards": {}}}))
    with pytest.raises(ValueError, match="different pinned files"):
        languages.evaluate(*workspace.arguments)
    report.write_text(original)

    path = next(cache.iterdir())
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ValueError, match="SHA-256"):
        languages.evaluate(*workspace.arguments)

    monkeypatch.setitem(sys.modules, "pycld2", None)
    with pytest.raises(ValueError, match="pip install pycld2"):
        languages.evaluate(*workspace.arguments)
