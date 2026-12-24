"""Build and atomically publish a local SQLite and vector index."""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import re
import sqlite3
import tempfile
import zlib
from contextlib import closing
from pathlib import Path
from unicodedata import normalize
from zipfile import BadZipFile

import numpy as np

from .scholar_vectors import train_vectors

_TOKEN = re.compile(r"[^\W_]+")


def tokens(text: str) -> list[str]:
    """Keep ordered words including repeated words and stopwords."""
    return _TOKEN.findall(normalize("NFC", text).lower())


def title_bucket(words: list[str]) -> int:
    """Narrow a title lookup to a small bucket. Verify its contents before use."""
    return zlib.crc32(" ".join(words).encode("utf-8"))


SCHEMA = """
CREATE TABLE papers(id TEXT UNIQUE, doi TEXT, year INTEGER, citations INTEGER,
                    field TEXT, oa INTEGER, title TEXT, payload TEXT);
CREATE VIRTUAL TABLE words USING fts5(title, topics, authors, venue, field,
                                     content='', tokenize='porter unicode61 remove_diacritics 2');
CREATE TABLE edges(src INTEGER, dst INTEGER, PRIMARY KEY(src, dst)) WITHOUT ROWID;
"""
# Sorting once after the import avoids random writes for millions of rows.
INDEXES = """
CREATE INDEX doi_index ON papers(doi);
CREATE INDEX reverse_edges ON edges(dst);
"""


def corpus(data: Path) -> Path:
    """Keep the original API selection reproducible alongside a larger snapshot."""
    selection = os.getenv("SCHOLAR_DATASET", "auto")
    compact = data / "catalog.jsonl.xz"
    if selection == "catalog":
        return compact
    if selection not in {"auto", "sample", "works", "extended", "atlas"}:
        raise ValueError("Invalid SCHOLAR_DATASET")
    if selection != "auto":
        return data / f"{selection}.jsonl"
    extended = data / "extended.jsonl"
    path = data / "works.jsonl"
    if extended.exists() and (
        not path.is_file() or extended.stat().st_mtime_ns >= path.stat().st_mtime_ns
    ):
        return extended
    if path.is_file():
        return path
    return compact if compact.is_file() else data / "sample.jsonl"


def generation(path: Path) -> str:
    """Invalidate the index when the corpus is replaced or schema changes."""
    info = path.stat()
    key = f"1:{path.resolve()}:{info.st_size}:{info.st_mtime_ns}:{info.st_ino}"
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def filter_data(directory: Path) -> tuple[list[str], np.ndarray, int, int]:
    """Read compact filters without scanning publication payloads on every startup."""
    target = directory / "filters-v2.npz"
    if target.is_file():
        with np.load(target, allow_pickle=False) as archive:
            return (
                archive["fields"].tolist(),
                archive["meta"],
                int(archive["with_doi"]),
                int(archive["links"]),
            )

    # Also handle pre-existing generations created before filter caching.
    uri = (directory / "papers.db").resolve().as_uri() + "?mode=ro&immutable=1"
    codes: dict[str, int] = {}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute(
            "SELECT year, coalesce(citations,-1), coalesce(oa,-1), field, title "
            "FROM papers ORDER BY rowid"
        )
        meta = np.fromiter(
            (
                (
                    year,
                    cites,
                    oa,
                    codes.setdefault(field, len(codes)),
                    title_bucket(tokens(title)),
                )
                for year, cites, oa, field, title in rows
            ),
            dtype=[
                ("year", "i4"),
                ("citations", "i8"),
                ("oa", "i1"),
                ("field", "i4"),
                ("title_bucket", "u4"),
            ],
        )
        with_doi = db.execute("SELECT COUNT(*) FROM papers WHERE doi != ''").fetchone()[
            0
        ]
        links = db.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    fields = sorted(codes)
    places = np.argsort([codes[field] for field in fields])
    meta["field"] = places[meta["field"]]
    try:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            staged = Path(tmp) / target.name
            np.savez(
                staged,
                fields=np.asarray(fields),
                meta=meta,
                with_doi=with_doi,
                links=links,
            )
            staged.replace(target)
    except PermissionError:
        # A read-only cache from an older deployment is still searchable.
        pass
    return fields, meta, with_doi, links


def _populate(db: sqlite3.Connection, path: Path) -> list[str]:
    # An upper bound of 1 GiB, allocated only as the database grows.
    db.execute("PRAGMA cache_size=-1048576")
    db.executescript(SCHEMA)
    documents: list[str] = []
    stream = (
        lzma.open(path, "rt", encoding="utf-8")
        if path.suffix == ".xz"
        else path.open(encoding="utf-8")
    )
    with stream as source:
        ids = {json.loads(line)["id"]: i for i, line in enumerate(source)}
        source.seek(0)
        for i, line in enumerate(source):
            row = json.loads(line)
            title, field = row["title"], row["field"]
            topics = " ".join(row["keywords"])
            db.execute(
                "INSERT INTO papers(rowid,id,doi,year,citations,field,oa,title,payload) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    row["id"],
                    row["doi"].lower(),
                    row["year"],
                    row["citations"],
                    field,
                    row["openAccess"],
                    title,
                    line,
                ),
            )
            db.execute(
                "INSERT INTO words(rowid,title,topics,authors,venue,field) "
                "VALUES(?,?,?,?,?,?)",
                (i, title, topics, " ".join(row["authors"]), row["venue"], field),
            )
            db.executemany(
                "INSERT OR IGNORE INTO edges VALUES(?,?)",
                ((i, ids[r]) for r in row["references"] if r in ids and ids[r] != i),
            )
            documents.append(f"{title} {title} {topics}")
    if not documents:
        raise ValueError("Empty scholarly corpus")
    db.execute("INSERT INTO words(words) VALUES('optimize')")
    db.commit()
    db.executescript(INDEXES)
    return documents


def _cache_root() -> Path:
    return Path(
        os.getenv("SCHOLAR_CACHE_DIR", Path.home() / ".cache/abundance/scholar")
    )


def find_prepared(version: str) -> Path:
    """Return a finished index. Raise OSError if anything would have to be built.

    `build` accepts any existing directory, because it only publishes complete
    ones. A partial copy must not count as ready, so this reads its core files.
    """
    directory = _cache_root() / version
    database, filters = directory / "papers.db", directory / "filters-v2.npz"
    if not database.is_file() or not filters.is_file():
        raise FileNotFoundError("No prepared title index")
    uri = database.resolve().as_uri() + "?mode=ro&immutable=1"
    try:
        size = len(filter_data(directory)[1])
        with closing(sqlite3.connect(uri, uri=True)) as db:
            # Row numbers start at 0. SQLite rejects a file that was cut off.
            last = [
                db.execute(f"SELECT max({column}) FROM {table}").fetchone()[0]
                for column, table in (("rowid", "papers"), ("id", "words_docsize"))
            ]
            db.execute("SELECT 1 FROM edges LIMIT 1").fetchone()
    except (sqlite3.Error, ValueError, KeyError, EOFError, BadZipFile) as exc:
        raise OSError("Damaged title index") from exc
    if last != [size - 1, size - 1]:
        raise OSError("Incomplete title index")
    return directory


def build(path: Path, version: str) -> Path:
    """Publish a complete index in the cache, preserving in-flight readers."""
    root = _cache_root()
    target = root / version
    if target.is_dir():
        return target
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        directory = Path(temp)
        with closing(sqlite3.connect(directory / "papers.db")) as db:
            documents = _populate(db, path)
        train_vectors(documents, directory)
        filter_data(directory)
        if generation(path) != version:
            raise OSError("Corpus replaced while building")
        try:
            directory.rename(target)
        except OSError:
            # A different worker may have finished the same generation.
            if not target.is_dir():
                raise
    return target
