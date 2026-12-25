"""Serve public scholarly metadata from a local index without model API calls."""

from __future__ import annotations

import argparse
import json
import logging
import lzma
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, Thread
from typing import Any, Literal
from urllib.parse import unquote

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from .publication_notices import PublicationNotices, bundled_notices
from .scholar_index import (
    SCHEMA,
    build,
    corpus,
    filter_data,
    find_prepared,
    generation,
    title_bucket,
    tokens,
)
from .scholar_multilingual import ARRAY, NeuralIndex
from .scholar_translation import Translator, model_directory
from .scholar_vectors import LARGE, Shortlist, Vectors, closest

Method = Literal["lexical", "hybrid", "semantic"]
Sort = Literal["relevance", "year", "citations"]
_STOP = set("a an and are as at by for from in is of on or the to with".split())
_QUOTES = {'"': '"', "„": "“", "“": "”"}
_WORK = re.compile(r"(?:https?://openalex.org/)?(W\d+)", re.I)
_DOI_PREFIX = re.compile(r"(?P<resolver>https?://(?:dx\.)?doi\.org/)|doi:\s*", re.I)
_DOI = re.compile(r"10\.\d{4,9}/\S+")
# The smallest threshold that excludes a similarity of zero.
_POSITIVE = float(np.nextafter(np.float32(0), np.float32(1)))


def _doi(q: str) -> str | None:
    """Decode only resolver paths. Percent escapes in bare DOI names are literal."""
    if prefix := _DOI_PREFIX.match(q):
        q = q[prefix.end() :]
        if prefix["resolver"]:
            # Cut before decoding. An encoded "?" or "#" is part of the name.
            q = unquote(re.split(r"[?#]", q, maxsplit=1)[0])
    return q.lower() if _DOI.fullmatch(q) else None


def _terms(q: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokens(q) if t not in _STOP))


def _query_terms(q: str, method: Method) -> tuple[list[str], bool]:
    """Keep stopwords and repetitions for a single quoted FTS phrase."""
    q = q.strip()
    if method != "semantic" and len(q) >= 2 and _QUOTES.get(q[0]) == q[-1]:
        return tokens(q[1:-1]), True
    return _terms(q), False


def is_identifier(q: str) -> bool:
    """Recognize a query that names one work by DOI or OpenAlex ID."""
    q = q.strip()
    return bool(_WORK.fullmatch(q) or _doi(q))


def search_terms(q: str) -> list[str]:
    """Return the distinct words that catalog search would use."""
    return _terms(q)


def _matches(db: sqlite3.Connection, expression: str) -> np.ndarray:
    """Return every hit with its BM25 score. This costs over 1 us per hit."""
    return np.fromiter(
        db.execute(
            "SELECT rowid, -bm25(words,8,2,4,1,1) FROM words WHERE words MATCH ?",
            (expression,),
        ),
        dtype=[("row", "i8"), ("score", "f8")],
    )


def _stems(words: list[str]) -> list[str | None]:
    """Stem words exactly as the index does. Words it splits have no stem."""
    tokenizer = re.search(r"tokenize='[^']+'", SCHEMA)
    assert tokenizer is not None
    found: dict[int, list[str]] = {}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(f"CREATE VIRTUAL TABLE t USING fts5(word, {tokenizer[0]})")
        db.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, instance)")
        db.executemany("INSERT INTO t(rowid, word) VALUES(?,?)", enumerate(words))
        for term, row in db.execute("SELECT term, doc FROM v"):
            found.setdefault(row, []).append(term)
    stems = [found.get(row, []) for row in range(len(words))]
    return [stem[0] if len(stem) == 1 else None for stem in stems]


class _CommonTerms:
    """Keep the BM25 scores of the few words that occur in very many works.

    BM25 adds one independent value per query term. Adding stored values in
    query order therefore gives exactly the score that SQLite computes. The
    words come from the catalog and never from a query.
    """

    minimum = 250_000
    postings = 30_000_000

    def __init__(self) -> None:
        self._terms: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    def load(self, db: sqlite3.Connection, size: int) -> None:
        """Find common words in a sample, then read their complete hit lists."""
        words: Counter[str] = Counter()
        sample = np.linspace(0, size - 1, min(size, 4000), dtype=int)
        for paper in _papers(db, sample):
            text = [paper["title"], paper["venue"], paper["field"]]
            text += paper["keywords"] + paper["authors"]
            words.update(set(tokens(" ".join(text))) - _STOP)
        # Half the expected number tolerates sampling error. All words are then
        # counted exactly, and the most common ones are loaded first.
        least = len(sample) * self.minimum / size / 2
        common: Counter[str] = Counter()
        spelling: dict[str, str] = {}
        ranked = words.most_common()
        for (word, count), stem in zip(ranked, _stems([w for w, _ in ranked])):
            # Single letters are mostly initials, which few questions contain.
            if stem is not None and len(stem) > 1:
                common[stem] += count
                spelling.setdefault(stem, word)
        total = memory = 0
        for stem, count in common.most_common():
            if count < least:
                break
            match = f'"{spelling[stem]}"'
            hits = db.execute(
                "SELECT count(*) FROM words WHERE words MATCH ?", (match,)
            ).fetchone()[0]
            if hits < self.minimum or total + hits > self.postings:
                continue
            found = _matches(db, match)
            # Frequencies and lengths repeat, so few distinct scores exist.
            values, codes = np.unique(found["score"], return_inverse=True)
            codes = codes.astype(np.min_scalar_type(len(values)))
            rows = found["row"].astype(np.uint32)
            self._terms[stem] = rows, codes, values
            total += hits
            memory += rows.nbytes + codes.nbytes + values.nbytes
        logging.getLogger(__name__).info(
            "%d common words use %.1f GB of memory", len(self._terms), memory / 1e9
        )

    def add_scores(
        self, db: sqlite3.Connection, terms: list[str], scores: np.ndarray
    ) -> None:
        """Add the BM25 score of any of these words to an array of zeros."""
        stems = _stems(terms) if self._terms else [None] * len(terms)
        stored = [self._terms.get(stem) if stem else None for stem in stems]
        if not any(stored):
            hits = _matches(db, " OR ".join(f'"{term}"' for term in terms))
            scores[hits["row"]] = hits["score"]
            return
        for term, known in zip(terms, stored, strict=True):
            if known:
                rows, codes, values = known
                scores[rows] += values[codes]
            else:
                hits = _matches(db, f'"{term}"')
                scores[hits["row"]] += hits["score"]


def _papers(db: sqlite3.Connection, rows: np.ndarray) -> list[dict[str, Any]]:
    return [
        json.loads(
            db.execute(
                "SELECT payload FROM papers WHERE rowid=?", (int(i),)
            ).fetchone()[0]
        )
        for i in rows
    ]


def _best(scores: np.ndarray, mask: np.ndarray, k: int) -> np.ndarray:
    rows = np.flatnonzero(mask)
    if len(rows) > k:
        rows = rows[np.argpartition(-scores[rows], k - 1)[:k]]
    return rows[np.lexsort((rows, -scores[rows]))]


def _leading(rows: np.ndarray, columns: list[np.ndarray], end: int) -> np.ndarray:
    """Return the first rows of a full descending sort without sorting the rest.

    Columns are ordered by priority. Complete ties keep ascending row order.
    """
    if end <= 0:
        return rows[:0]
    chosen: list[np.ndarray] = []
    tied, needed = rows, end
    for column in columns:
        if len(tied) <= needed:
            break
        # Rows before the cutoff are certain. Only its ties need the next column.
        values = -column[tied]
        cutoff = np.partition(values, needed - 1)[needed - 1]
        chosen.append(tied[values < cutoff])
        needed -= len(chosen[-1])
        tied = tied[values == cutoff]
    chosen.append(tied[:needed])
    top = np.sort(np.concatenate(chosen))
    return top[np.lexsort([-column[top] for column in reversed(columns)])]


class _Columns:
    """Store every filter contiguously. Packed records read 21 bytes per value."""

    def __init__(self, records: np.ndarray) -> None:
        self._size = len(records)
        names = records.dtype.names or ()
        self._columns = {name: records[name].copy() for name in names}

    def __len__(self) -> int:
        return self._size

    def __getitem__(self, name: str) -> np.ndarray:
        return self._columns[name]


class Scholar:
    """Keep immutable filters and memory-mapped embeddings for one generation."""

    def __init__(self, directory: Path) -> None:
        """Load the catalog in rowid order, aligned with the document vectors."""
        self.uri = (directory / "papers.db").resolve().as_uri() + "?mode=ro&immutable=1"
        self.vectors = Vectors(directory)
        self.fields, records, with_doi, links = filter_data(directory)
        self.meta = _Columns(records)
        self._whole = self.profile(np.arange(len(self.meta)))
        self.statistics = {
            "size": len(self.meta),
            "withDoi": with_doi,
            "links": links,
            **self._whole,
        }
        self.neural: NeuralIndex | None = None
        if (directory / ARRAY).is_file():
            try:
                self.neural = NeuralIndex(directory, len(self.meta))
            except (OSError, ImportError, ValueError, RuntimeError):
                logging.getLogger(__name__).warning(
                    "Multilingual search unavailable. Check model files and dependencies."
                )

        self.translator: Translator | None = None
        if self.neural is not None and os.getenv("SCHOLAR_QUERY_TRANSLATION") == "1":
            try:
                self.translator = Translator(model_directory())
            except Exception:
                # The optional runtime can also throw native inference errors.
                logging.getLogger(__name__).warning(
                    "Query translation unavailable. Check model files and dependencies."
                )

        self._common = _CommonTerms()
        self._shortlists: list[Shortlist] = []
        self.warmed = Event()
        if len(self.meta) < LARGE:
            self.warmed.set()
            return
        # Every request would otherwise read gigabytes from disk or cache.
        if os.getenv("SCHOLAR_SEARCH_MEMORY") != "0":
            self._shortlists = [
                Shortlist(index.documents)
                for index in (self.vectors, self.neural)
                if index is not None and index.documents is not None
            ]
        try:
            Thread(target=self._warm, daemon=True).start()
        except RuntimeError:
            logging.getLogger(__name__).warning("Search warm-up could not start")
            self._finish_warming()

    def _warm(self) -> None:
        """Load what every search reads, so that no request waits for the disk.

        The default search comes first. Results are the same at every stage.
        """
        steps = [shortlist.load for shortlist in self._shortlists]
        steps.insert(1, self._read_lengths)
        if os.getenv("SCHOLAR_SEARCH_MEMORY") != "0":
            steps.append(self._load_common)
        try:
            for step in steps:
                try:
                    step()
                except Exception as exc:
                    # Every step is optional and independent of the others.
                    logging.getLogger(__name__).warning(
                        "Search warm-up failed: %s", type(exc).__name__
                    )
        finally:
            self._finish_warming()

    def _finish_warming(self) -> None:
        for shortlist in self._shortlists:
            shortlist.release()
        self.warmed.set()

    def _read_lengths(self) -> None:
        # BM25 looks up the length of every hit in this small table. Reading
        # it in order avoids one disk access per hit.
        with closing(self.connect()) as db:
            db.execute("SELECT sum(length(sz)) FROM words_docsize").fetchone()

    def _load_common(self) -> None:
        with closing(self.connect()) as db:
            self._common.load(db, len(self.meta))

    def _nearest(
        self,
        index: Vectors | NeuralIndex,
        query: Any,
        eligible: np.ndarray,
        least: float,
        k: int,
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """Return the best eligible rows with their exact cosine similarity."""
        for shortlist in self._shortlists:
            if shortlist.documents is index.documents:
                vector = index.vector(query)
                if vector is None:
                    return None
                if found := shortlist.nearest(vector, eligible, least, k):
                    return found
        cosine = index.similarities(query)
        if cosine is None:
            return None
        rows = np.flatnonzero(eligible)
        return closest(cosine[rows], rows, least, k)

    def connect(self) -> sqlite3.Connection:
        """Open an independent read-only connection for one request."""
        return sqlite3.connect(self.uri, uri=True)

    def profile(self, rows: np.ndarray) -> dict[str, Any]:
        """Aggregate the whole result set, independent of the displayed page."""
        fields = np.bincount(self.meta["field"][rows], minlength=len(self.fields))
        years = np.bincount(self.meta["year"][rows])
        return {
            "fields": {
                name: int(count)
                for name, count in zip(self.fields, fields, strict=True)
                if count
            },
            "years": {str(year): int(years[year]) for year in np.flatnonzero(years)},
            "openAccess": int(np.count_nonzero(self.meta["oa"][rows] == 1)),
        }

    def _profile(self, rows: np.ndarray) -> dict[str, Any]:
        return self._whole if len(rows) == len(self.meta) else self.profile(rows)

    def _promote_complete_titles(
        self,
        db: sqlite3.Connection,
        eligible: np.ndarray,
        scores: np.ndarray,
        terms: list[str],
    ) -> None:
        # A complete title should precede incidental phrase matches in
        # longer titles or other fields. Preserve exact phrase admission
        # and the BM25 order within each group. A hash hit is never proof.
        bucket = self.meta["title_bucket"] == title_bucket(terms)
        boost = scores.max()
        for row in np.flatnonzero(bucket & eligible & (scores > 0)):
            stored = db.execute(
                "SELECT title FROM papers WHERE rowid=?", (int(row),)
            ).fetchone()[0]
            if tokens(stored) == terms:
                scores[row] += boost

    def _scores(
        self, db: sqlite3.Connection, q: str, eligible: np.ndarray, method: Method
    ) -> np.ndarray:
        scores = np.zeros(len(eligible))
        work, doi = _WORK.fullmatch(q), _doi(q)
        if work or doi:
            if work:
                matches = db.execute(
                    "SELECT rowid FROM papers WHERE id=?", (work[1].upper(),)
                )
            else:
                assert doi is not None
                matches = db.execute("SELECT rowid FROM papers WHERE doi=?", (doi,))
            for (i,) in matches:
                scores[i] = 1
            return scores
        terms, quoted = _query_terms(q, method)
        if not terms:
            return scores
        if method == "semantic":
            if self.neural is None:
                raise ValueError("Semantic index is not installed")
            # Neighbors are suggestions, not evidence. Cap this list even for
            # common queries and never interpret similarity as probability.
            if found := self._nearest(self.neural, q, eligible, _POSITIVE, 100):
                scores[found[0]] = found[1]
            return scores
        # FTS checks adjacent tokens within one column using the index's Porter
        # stemming. Only extracted words enter the generated MATCH expression.
        self._common.add_scores(db, [" ".join(terms)] if quoted else terms, scores)
        if quoted:
            self._promote_complete_titles(db, eligible, scores, terms)
            return scores
        if method == "lexical":
            return scores

        neighbors = self._nearest(self.vectors, " ".join(terms), eligible, 0.65, 100)
        if neighbors is None:
            return scores
        # Weighted reciprocal rank fusion. Preserve lexical tail for pagination.
        lexical = np.flatnonzero(eligible & (scores > 0))
        lexical = lexical[np.argsort(-scores[lexical], kind="stable")]
        scores[lexical] = 1 / (30 + np.arange(len(lexical)))
        semantic = neighbors[0]
        scores[semantic] += 0.65 / (30 + np.arange(len(semantic)))

        # Boost matching phrases and coverage in titles among leading candidates.
        phrase = " ".join(terms)
        for row in _best(scores, eligible & (scores > 0), 150):
            title = db.execute(
                "SELECT title FROM papers WHERE rowid=?", (int(row),)
            ).fetchone()[0]
            words = _terms(title)
            coverage = len(set(words).intersection(terms)) / len(terms)
            exact = f" {phrase} " in f" {' '.join(words)} "
            # A vector neighbor can agree on the broad topic while omitting
            # a distinguishing word. Reward all query terms in any order.
            complete = len(terms) >= 2 and coverage == 1
            scores[row] *= 1 + coverage + complete + exact + 4 * (words == terms)
        return scores

    def search(
        self,
        q: str = "",
        field: str = "",
        since: int = 0,
        oa: bool | None = None,
        sort: Sort = "relevance",
        offset: int = 0,
        limit: int = 20,
        method: Method = "hybrid",
        profile: bool = False,
    ) -> dict[str, Any]:
        """Rank a filtered corpus and retrieve just the requested page."""
        q = q.strip()
        eligible = self.meta["year"] >= since
        if field:
            code = self.fields.index(field) if field in self.fields else -1
            eligible &= self.meta["field"] == code
        if oa is not None:
            eligible &= self.meta["oa"] == oa
        with closing(self.connect()) as db:
            columns = [self.meta["citations"]]
            if q:
                scores = self._scores(db, q, eligible, method)
                eligible &= scores > 0
                columns.insert(0, scores)
            if sort != "relevance":
                columns.insert(0, self.meta[sort])
            rows = np.flatnonzero(eligible)
            items = _papers(db, _leading(rows, columns, offset + limit)[offset:])
        return dict(
            items=items,
            total=len(rows),
            size=len(eligible),
            fields=self.fields,
            method=method,
            **({"profile": self._profile(rows)} if profile else {}),
            **({"semanticAvailable": True} if self.neural else {}),
        )

    def paper(self, key: str, *, related: bool = True) -> dict[str, Any] | None:
        """Resolve local graph edges and nearest papers, excluding the seed.

        Without `related`, the vector search is skipped and its key is absent.
        """
        with closing(self.connect()) as db:
            record = db.execute(
                "SELECT rowid, payload FROM papers WHERE id=?", (key,)
            ).fetchone()
            if record is None:
                return None
            row, payload = record
            paper = json.loads(payload)
            refs = db.execute("SELECT dst FROM edges WHERE src=?", (row,))
            incoming = db.execute("SELECT src FROM edges WHERE dst=?", (row,))
            cites = self.meta["citations"]
            targets = _mask(len(cites), refs)
            sources = _mask(len(cites), incoming)
            references = _best(cites, targets, 40)
            cited_by = _best(cites, sources, 40)
            result = dict(
                paper=paper,
                referenceCount=int(targets.sum()),
                citedByCount=int(sources.sum()),
                references=_papers(db, references),
                citedBy=_papers(db, cited_by),
            )
            if related:
                others = np.ones(len(cites), dtype=bool)
                others[row] = False
                neighbors = self._nearest(self.vectors, row, others, 0.5, 10)
                nearest = neighbors[0] if neighbors else np.array([], dtype=int)
                result["related"] = _papers(db, nearest)
            return result


def _mask(size: int, cursor: sqlite3.Cursor) -> np.ndarray:
    mask = np.zeros(size, dtype=bool)
    for (i,) in cursor:
        mask[i] = True
    return mask


class ScholarCatalog:
    """Load the catalog once for the public routes and the research agent."""

    def __init__(self, data: Path, *, prepared_only: bool = False) -> None:
        """Defer loading to the first search.

        With `prepared_only`, a missing index is an error and never built. The
        index stays in use until a restart, even if the catalog file changes.
        """
        self._data = data
        self._prepared_only = prepared_only
        self._lock = Lock()
        self._index: Scholar | None = None
        self.version = ""

    def current(self) -> Scholar:
        """Return the shared index, rebuilt only if the catalog file changed."""
        with self._lock:
            if self._prepared_only and self._index is not None:
                return self._index
            path = corpus(self._data)
            key = generation(path)
            if self._index is None or key != self.version:
                self._index = Scholar(
                    find_prepared(key) if self._prepared_only else build(path, key)
                )
                self.version = key
            return self._index


def scholar_router(
    data: Path | ScholarCatalog, notices: PublicationNotices | None = None
) -> APIRouter:
    """Expose bounded, read-only search and graph operations."""
    register = bundled_notices() if notices is None else notices
    check = register.check.public()

    def noted(paper: dict[str, Any]) -> dict[str, Any]:
        """Show the status beside a work. The index and its order stay the same."""
        notice = register.find(paper.get("doi"), paper.get("url"))
        return {**paper, "notice": notice.public()} if notice else paper

    catalog = data if isinstance(data, ScholarCatalog) else ScholarCatalog(data)
    router = APIRouter(prefix="/api/v1/scholar", tags=["scholar"])
    slots = BoundedSemaphore(4)
    translation_slots = BoundedSemaphore(2)

    def current() -> Scholar:
        try:
            return catalog.current()
        except (OSError, sqlite3.Error, ValueError, EOFError, lzma.LZMAError) as exc:
            raise HTTPException(503, "Search index unavailable") from exc

    @router.get("/search")
    def search(
        q: str = Query("", max_length=256),
        field: str = Query("", max_length=120),
        since: int = Query(0, ge=0, le=2100),
        oa: bool | None = None,
        sort: Sort = "relevance",
        offset: int = Query(0, ge=0, le=10000),
        limit: int = Query(20, ge=1, le=50),
        method: Method = "hybrid",
        profile: bool = False,
        translate: Literal["de-en"] | None = None,
    ) -> dict[str, Any]:
        if translate and (
            method != "semantic"
            or not _terms(q)
            or _doi(q.strip())
            or _WORK.fullmatch(q.strip())
            or _query_terms(q, "lexical")[1]
        ):
            raise HTTPException(422, "Translation requires a semantic text query")
        # A DOI is a single exact lookup even if its URL contains many tokens.
        if method != "semantic" and _doi(q.strip()) is None:
            terms, _ = _query_terms(q, method)
            if len(terms) > 16:
                raise HTTPException(422, "Use at most 16 search terms")
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "Search busy")
        try:
            service = current()
            if method == "semantic" and service.neural is None:
                raise HTTPException(503, "Semantic index unavailable")
            if translate:
                if service.translator is None:
                    raise HTTPException(503, "Query translation unavailable")
                if not translation_slots.acquire(blocking=False):
                    raise HTTPException(503, "Translation busy")
                try:
                    q = service.translator.translate(q)
                except ValueError:
                    raise HTTPException(
                        422, "Could not translate this question"
                    ) from None
                except Exception:
                    raise HTTPException(503, "Query translation unavailable") from None
                finally:
                    translation_slots.release()
            result = service.search(
                q, field, since, oa, sort, offset, limit, method, profile
            )
            if translate:
                result["translatedQuery"] = q
            result["items"] = [noted(item) for item in result["items"]]
            return {**result, "notices": check}
        finally:
            slots.release()

    @router.get("/stats")
    def stats() -> dict[str, Any]:
        """Report coverage measured on the exact index serving this request."""
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "Search busy")
        try:
            service = current()
            return {
                **service.statistics,
                "semanticAvailable": service.neural is not None,
                "translationAvailable": service.translator is not None,
                "notices": check,
            }
        finally:
            slots.release()

    @router.get("/paper")
    def paper(
        id: str = Query(min_length=1, max_length=80), related: bool = True
    ) -> dict[str, Any]:
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "Search busy")
        try:
            result = current().paper(id, related=related)
            if result is None:
                raise HTTPException(404, "Paper not found")
            lists = [name for name in ("references", "citedBy", "related") if name in result]
            return {
                **result,
                "paper": noted(result["paper"]),
                **{name: [noted(item) for item in result[name]] for name in lists},
                "notices": check,
            }
        finally:
            slots.release()

    return router


def main() -> None:
    """Prebuild the same index used by the HTTP routes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    path = args.data / "sample.jsonl" if args.sample else corpus(args.data)
    index = Scholar(build(path, generation(path)))
    sys.stdout.write(
        f"Indexed {len(index.meta):,} papers in {len(index.fields)} fields ({path.name})\n"
    )


if __name__ == "__main__":
    main()
