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
from contextlib import closing
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any, Literal
from urllib.parse import unquote

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from .scholar_index import build, corpus, filter_data, generation, title_bucket, tokens
from .scholar_multilingual import ARRAY, NeuralIndex
from .scholar_translation import Translator, model_directory
from .scholar_vectors import Vectors

Method = Literal["lexical", "hybrid", "semantic"]
Sort = Literal["relevance", "year", "citations"]
_STOP = set("a an and are as at by for from in is of on or the to with".split())
_QUOTES = {'"': '"', "„": "“", "“": "”"}
_WORK = re.compile(r"(?:https?://openalex.org/)?(W\d+)", re.I)
_DOI_PREFIX = re.compile(r"(?P<resolver>https?://(?:dx\.)?doi\.org/)|doi:\s*", re.I)
_DOI = re.compile(r"10\.\d{4,9}/\S+")


def _doi(q: str) -> str | None:
    """Decode only resolver paths. Percent escapes in bare DOI names are literal."""
    if prefix := _DOI_PREFIX.match(q):
        q = q[prefix.end() :]
        if prefix["resolver"]:
            q = unquote(q)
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


class Scholar:
    """Keep immutable filters and memory-mapped embeddings for one generation."""

    def __init__(self, directory: Path) -> None:
        """Load the catalog in rowid order, aligned with the document vectors."""
        self.uri = (directory / "papers.db").resolve().as_uri() + "?mode=ro&immutable=1"
        self.vectors = Vectors(directory)
        self.fields, self.meta, with_doi, links = filter_data(directory)
        self.statistics = {
            "size": len(self.meta),
            "withDoi": with_doi,
            "links": links,
            **self.profile(np.arange(len(self.meta))),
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

    def connect(self) -> sqlite3.Connection:
        """Open an independent read-only connection for one request."""
        return sqlite3.connect(self.uri, uri=True)

    def profile(self, rows: np.ndarray) -> dict[str, Any]:
        """Aggregate the whole result set, independent of the displayed page."""
        selected = self.meta[rows]
        fields = np.bincount(selected["field"], minlength=len(self.fields))
        years = np.bincount(selected["year"])
        return {
            "fields": {
                name: int(count)
                for name, count in zip(self.fields, fields, strict=True)
                if count
            },
            "years": {str(year): int(years[year]) for year in np.flatnonzero(years)},
            "openAccess": int(np.count_nonzero(selected["oa"] == 1)),
        }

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
            similarity = self.neural.similarities(q)
            # Neighbors are suggestions, not evidence. Cap this list even for
            # common queries and never interpret similarity as probability.
            rows = _best(similarity, eligible & (similarity > 0), 100)
            scores[rows] = similarity[rows]
            return scores
        # FTS checks adjacent tokens within one column using the index's Porter
        # stemming. Only extracted words enter the generated MATCH expression.
        phrases = [" ".join(terms)] if quoted else terms
        expression = " OR ".join(f'"{phrase}"' for phrase in phrases)
        hits = np.fromiter(
            db.execute(
                "SELECT rowid, -bm25(words,8,2,4,1,1) FROM words WHERE words MATCH ?",
                (expression,),
            ),
            dtype=[("row", "i8"), ("score", "f8")],
        )
        scores[hits["row"]] = hits["score"]
        if quoted:
            self._promote_complete_titles(db, eligible, scores, terms)
            return scores
        if method == "lexical":
            return scores

        cosine = self.vectors.similarities(" ".join(terms))
        if cosine is None:
            return scores
        # Weighted reciprocal rank fusion. Preserve lexical tail for pagination.
        lexical = np.flatnonzero(eligible & (scores > 0))
        lexical = lexical[np.argsort(-scores[lexical], kind="stable")]
        scores[lexical] = 1 / (30 + np.arange(len(lexical)))
        semantic = _best(cosine, eligible & (cosine >= 0.65), 100)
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
            **({"profile": self.profile(rows)} if profile else {}),
            **({"semanticAvailable": True} if self.neural else {}),
        )

    def paper(self, key: str) -> dict[str, Any] | None:
        """Resolve local graph edges and nearest papers, excluding the seed."""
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
            cosine = self.vectors.similarities(row)
            if cosine is None:
                related = np.array([], dtype=int)
            else:
                cosine[row] = -1
                related = _best(cosine, cosine >= 0.5, 10)
            return dict(
                paper=paper,
                referenceCount=int(targets.sum()),
                citedByCount=int(sources.sum()),
                references=_papers(db, references),
                citedBy=_papers(db, cited_by),
                related=_papers(db, related),
            )


def _mask(size: int, cursor: sqlite3.Cursor) -> np.ndarray:
    mask = np.zeros(size, dtype=bool)
    for (i,) in cursor:
        mask[i] = True
    return mask


class ScholarCatalog:
    """Load the catalog once for the public routes and the research agent."""

    def __init__(self, data: Path) -> None:
        """Defer loading to the first search."""
        self._data = data
        self._lock = Lock()
        self._index: Scholar | None = None
        self.version = ""

    def current(self) -> Scholar:
        """Return the shared index, rebuilt only if the catalog file changed."""
        with self._lock:
            path = corpus(self._data)
            key = generation(path)
            if self._index is None or key != self.version:
                self._index = Scholar(build(path, key))
                self.version = key
            return self._index


def scholar_router(data: Path | ScholarCatalog) -> APIRouter:
    """Expose bounded, read-only search and graph operations."""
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
            return result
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
            }
        finally:
            slots.release()

    @router.get("/paper")
    def paper(id: str = Query(min_length=1, max_length=80)) -> dict[str, Any]:
        if not slots.acquire(blocking=False):
            raise HTTPException(503, "Search busy")
        try:
            result = current().paper(id)
            if result is None:
                raise HTTPException(404, "Paper not found")
            return result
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
