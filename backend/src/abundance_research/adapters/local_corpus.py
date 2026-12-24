"""Local passage retrieval over a reviewed JSONL corpus, without network access."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import sqlite3
import threading
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import numpy as np

from abundance_research.adapters.index_cache import (
    index_directory,
    open_index,
    open_prepared,
)
from abundance_research.adapters.text_exclusions import (
    ExclusionError,
    TextExclusions,
    load_exclusions,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.application.works import doi_url, normalize_doi, work_key
from abundance_research.domain import (
    EvidenceRecord,
    Lead,
    Origin,
    ResearchUnit,
    SourceAssessment,
    SourceKind,
    TrackResult,
)
from abundance_research.observability import ArtifactKind, ArtifactRevision, ModelUsage

if TYPE_CHECKING:
    from abundance_research.adapters.openrouter_embeddings import OpenRouterEncoder
    from abundance_research.adapters.passage_vectors import PassageVectors

logger = logging.getLogger(__name__)

INDEX_VERSION = "fts5-de-en-v2"
# Increase when the tables change. Passages and scores depend on INDEX_VERSION.
_LAYOUT_VERSION = 2
PARAPHRASE_LICENSE = "original-note"
# Only text under this license may leave the machine. There is no setting for it.
MAX_TEXT_CHARS = 8000
PASSAGE_CHARS = 1500
# A passage must cover at least this share of the question's term weight.
# Chosen on the development questions in evals/rag_questions.json.
MIN_COVERAGE = 0.25
# An exact word form counts fully. A question word inside a longer compound
# counts almost as much. A mere part of the question's own compound counts less.
_INSIDE_COMPOUND = 0.8
_PART_OF_QUESTION = 0.5
_MIN_PART_CHARS = 5
_MAX_RELATED_TERMS = 64
_MAX_OVERLAP_CHARS = 300
_MAX_QUERY_TERMS = 32
_MAX_USAGE_ENTRIES = 1024
# FTS5 checks every term of an OR for each row, so long lists are split.
_TERMS_PER_QUERY = 16
_FIELDS = {"id", "title", "url", "year", "authors", "field", "license", "text"}
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[^\W_a-zß-öø-ÿ]|[\"“„(\[])")
_WORD = re.compile(r"[^\W_]{2,}")
_ACCENTS = re.compile("[\u0300-\u036f]+")
_FUNCTION_WORDS = frozenset(
    "a about above after against all also am among an and any are as at be because been "
    "before being below between both but by can cannot could did do does doing down during "
    "each few for from further had has have having he her here hers him his how if in into "
    "is it its itself just may me might more most much must my no nor not of off on once only "
    "or other our out over own same shall she should so some such than that the their them then "
    "there these they this those through to too under until up us versus very via vs was we "
    "were what when where whether which while who whom whose why will with within without "
    "would you your "
    "ab aber als am an anderen auch auf aus bei beim bis da dabei damit danach dann das dass "
    "dem den denen der deren des dessen die dies diese diesem diesen dieser dieses doch du "
    "durch ein eine einem einen einer eines er es für gegen gegenüber gibt hat hatte hatten "
    "haben ich ihr ihre ihrem ihren ihrer im in ins ist ja jede jeder jedes kann kein keine "
    "können lieber man mehr meist meisten mit nach neben nicht noch nur ob oder ohne pro sein "
    "seine seinen sehr sich sie sind so sollte sollten sowie über um und uns unter vom von vor "
    "war waren warum was weniger welche welchem welchen welcher welches wenn wer werden wie "
    "wir wird wo wurde wurden zu zum zur zwischen".split()
)
# These words phrase a request in either language without naming its subject.
_REQUEST_WORDS = (
    "cause change compare effect evidence finding good great impact influence large lead "
    "many paper research result role show strong study "
    "auswirken auswirkung beeinflussen beleg effekt einfluss ergebnis ergebnisse folge forschung führen "
    "gehen groß gut machen passieren rolle spielen stark studie verändern viel wirken wirkung zeigen"
)


def _fold(text: str) -> str:
    """Lowercase and remove accents, so that query and text spell words alike."""
    decomposed = unicodedata.normalize("NFKD", text.lower().replace("ß", "ss"))
    return _ACCENTS.sub("", decomposed)


@lru_cache(maxsize=1 << 16)
def _stem(word: str) -> str:
    """Reduce German and English inflection with one small rule set.

    The loop follows the idea of CISTEM (Weissweiler and Fraser, 2017), with
    added noun and English endings. Stems are index keys, not dictionary forms.
    """
    noun = re.fullmatch(r"(\w{4,})(?:ung|ing)(?:en|s)?", word)
    if noun:
        word = noun[1]
    while len(word) > 4:
        if len(word) > 5 and word.endswith(("em", "er", "nd", "ed")):
            word = word[:-2]
        elif word[-1] in "en" or (word[-1] in "st" and word[-2] != "s"):
            word = word[:-1]
        else:
            break
    return word


def _terms(text: str) -> list[str]:
    return [_stem(word) for word in _WORD.findall(_fold(text))]


_REQUEST_STEMS = frozenset(_terms(_REQUEST_WORDS))


@dataclass(frozen=True, slots=True)
class PassageHit:
    """One verbatim corpus passage, where `text[start:end] == passage`."""

    document_id: str
    title: str
    url: str
    year: int
    license: str
    passage: str
    start: int
    end: int
    score: float
    authors: tuple[str, ...] = ()


def is_released(hit: PassageHit) -> bool:
    """Decide by license alone whether a passage may reach a model or an event."""
    return hit.license == PARAPHRASE_LICENSE


def index_terms(text: str) -> list[str]:
    """Return the stems of all words in a text."""
    return _terms(text)


def question_terms(question: str) -> list[str]:
    """Return the distinct stems that carry the subject of a question."""
    return LocalCorpusEvidenceSource._question_terms(question)


def _identity(document_id: str, url: str, title: str, year: int | None, doi: str | None = None) -> str:
    key = work_key(doi=doi, url=url)
    if key.startswith(("doi:", "arxiv:")):
        return key
    if re.fullmatch(r"W\d+", document_id):
        return f"openalex:{document_id}"
    return work_key(url=url, title=title, year=year)


def bibliographic_lead(
    unit: ResearchUnit,
    origin: Origin,
    *,
    document_id: str,
    title: str,
    authors: Sequence[str],
    year: int | None,
    url: str,
    doi: str | None = None,
) -> Lead | None:
    """Describe a work without its text. The signature deliberately has no field for it."""
    title = " ".join(title.split())[:500]
    if not title:
        return None
    key = _identity(document_id, url, title, year, doi)
    doi = normalize_doi(doi) or normalize_doi(url)
    links = [
        # Preprints are open, while a DOI may lead to a paywall.
        f"https://arxiv.org/abs/{key.removeprefix('arxiv:')}" if key.startswith("arxiv:") else "",
        url,
        doi_url(doi) if doi else "",
    ]
    safe = [link for link in map(_citation_url, links) if link]
    # A catalog page describes the work but is not the original.
    urls = [link for link in safe if urlsplit(link).hostname != "openalex.org"]
    unique = {_work_key(link): link for link in reversed(urls)}
    return Lead(
        key=key[:500],
        title=title,
        authors=[name[:200] for name in authors if name.strip()][:8],
        year=year if year is not None and 1000 <= year <= 2100 else None,
        doi=doi if doi and len(doi) <= 300 else None,
        urls=list(reversed(unique.values()))[:3],
        origins=[origin],
        unit_id=unit.id,
        question=unit.intent if len(unit.intent) >= 3 else unit.question,
    )


class _CorpusError(ValueError):
    """A corpus problem described without file paths or document text."""


def split_passages(text: str, limit: int = PASSAGE_CHARS) -> list[tuple[int, int]]:
    """Return deterministic sentence-aligned spans with one sentence of overlap."""
    sentences: list[tuple[int, int]] = []
    edges = [0, *(match.end() for match in _SENTENCE_BREAK.finditer(text)), len(text)]
    for start, end in zip(edges, edges[1:]):
        # Break an oversized sentence at whitespace, or mid-word as a last resort.
        while len(text[start:end].rstrip()) > limit:
            cut = max(text.rfind(" ", start, start + limit), text.rfind("\n", start, start + limit))
            cut = cut + 1 if cut > start else start + limit
            sentences.append((start, cut))
            start = cut
        sentences.append((start, end))

    spans: list[tuple[int, int]] = []
    first = 0
    while first < len(sentences):
        last = first
        while (
            last + 1 < len(sentences)
            and len(text[sentences[first][0] : sentences[last + 1][1]].rstrip()) <= limit
        ):
            last += 1
        start, end = sentences[first][0], sentences[last][1]
        body = text[start:end]
        start += len(body) - len(body.lstrip())
        end -= len(body) - len(body.rstrip())
        if start < end:
            spans.append((start, end))
        if last + 1 == len(sentences):
            break
        # Repeat a short closing sentence so that references keep their context,
        # but only if the next passage still advances past this one.
        tail, following = sentences[last], sentences[last + 1]
        overlap = (
            last > first
            and tail[1] - tail[0] <= _MAX_OVERLAP_CHARS
            and len(text[tail[0] : following[1]].rstrip()) <= limit
        )
        first = last if overlap else last + 1
    return spans


def _citation_url(url: str) -> str | None:
    """Return a safe HTTPS link that still identifies the same work."""
    url = url.strip()
    for char, escaped in (("<", "%3C"), (">", "%3E"), ('"', "%22")):
        url = url.replace(char, escaped)
    if re.match(r"https://(?:dx\.)?doi\.org/", url, re.IGNORECASE):
        # These are legal DOI characters. As URL delimiters they would cut the DOI.
        url = url.replace("#", "%23").replace("?", "%3F")
    normalized = ResearchCapabilityPolicy.normalize_source_url(url)
    if (
        normalized is None
        or not normalized.startswith("https://")
        or not normalized.isprintable()
        or len(normalized) > 4000
    ):
        return None
    return normalized


def _work_key(url: str) -> str:
    """Compare DOI links case-insensitively, as DOI names require."""
    parts = urlsplit(url)
    if parts.hostname in {"doi.org", "dx.doi.org"}:
        return "https://doi.org" + parts.path.casefold()
    return url


def _parse_document(line: bytes) -> dict[str, Any]:
    try:
        row = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise _CorpusError("invalid UTF-8 JSON") from exc
    if not isinstance(row, dict) or set(row) != _FIELDS:
        raise _CorpusError("unexpected fields")
    for name in _FIELDS - {"year", "authors"}:
        if not isinstance(row[name], str) or (name != "field" and not row[name].strip()):
            raise _CorpusError(f"invalid {name}")
    if type(row["year"]) is not int or not 1000 <= row["year"] <= 2100:
        raise _CorpusError("invalid year")
    if not isinstance(row["authors"], list) or not all(
        isinstance(author, str) for author in row["authors"]
    ):
        raise _CorpusError("invalid authors")
    if len(row["text"]) > MAX_TEXT_CHARS:
        raise _CorpusError("text exceeds the length limit")
    url = _citation_url(row["url"])
    if url is None:
        raise _CorpusError("invalid url")
    return {**row, "url": url}


@dataclass(frozen=True, slots=True)
class CorpusStatus:
    """What an opened corpus searches. None marks an optional part not in use."""

    documents: int
    vectors: str | None
    exclusions: str | None


class LocalCorpusEvidenceSource:
    """Retrieve cited passages from one immutable corpus file.

    The index is built on first use and shared by all searches of the process. It
    stays in memory unless RAG_INDEX_DIR names a private directory to reuse it.
    Titles, authors and years never count as support for a hit.
    """

    name = "local-corpus"
    # The corpus stays local and has deterministic coverage. A configured
    # remote encoder may charge for the planned and original questions.
    offline = True

    def __init__(
        self,
        path: Path,
        *,
        passage_chars: int = PASSAGE_CHARS,
        embeddings: OpenRouterEncoder | None = None,
        prepared_only: bool = False,
    ) -> None:
        """Fingerprint the corpus and defer indexing to the first search.

        With `prepared_only`, a missing stored index is an error. Nothing is
        built or written, neither in the directory nor in memory.
        """
        self._path = Path(path)
        self._passage_chars = passage_chars
        self._prepared_only = prepared_only
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        self._vectors: PassageVectors | None = None
        # Without it, optional vectors use the local model and stay offline.
        self._embeddings = embeddings
        self._usage: dict[str, ModelUsage] = {}
        self._passage_count = 0
        # Passages of damaged texts. They keep their IDs but are never returned.
        self._excluded: frozenset[int] = frozenset()
        self._exclusions: TextExclusions | None = None
        # Sorted for prefix search. The second list holds reversed terms.
        self._vocabulary: tuple[list[str], list[str]] = ([], [])
        try:
            self._digest = self._hash_file()
        except OSError as exc:
            raise self._unavailable(exc) from exc

    def _hash_file(self) -> str:
        digest = sha256()
        with self._path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _unavailable(cause: Exception) -> ResearchFailure:
        return ResearchFailure(
            FailureCode.CONFIGURATION,
            "Der lokale Quellenkorpus ist nicht verfügbar oder ungültig.",
            cause=cause,
        )

    def observability_artifacts(self, model_alias: str) -> tuple[ArtifactRevision, ...]:
        """Name the exact corpus and, once loaded, the matching that is in use."""
        corpus = ArtifactRevision(
            kind=ArtifactKind.DATASET,
            name=self.name,
            version=f"{INDEX_VERSION}-{self._passage_chars}-{self._digest[:16]}",
        )
        if self._db is None:
            return (corpus,)
        # State the fallback explicitly instead of leaving out the vectors.
        matching = self._vectors.version if self._vectors else "lexical-only"
        artifacts = (
            corpus,
            ArtifactRevision(
                kind=ArtifactKind.MODEL, name=f"{self.name}-vectors", version=matching
            ),
        )
        if self._exclusions is None:
            return artifacts
        # The corpus version above names stored vectors and must stay the same.
        return (
            *artifacts,
            ArtifactRevision(
                kind=ArtifactKind.DATASET,
                name=f"{self.name}-text-exclusions",
                version=self._exclusions.version,
            ),
        )

    def _documents(self) -> Iterator[dict[str, Any]]:
        digest = sha256()
        seen: set[str] = set()
        with self._path.open("rb") as stream:
            for number, line in enumerate(stream, start=1):
                digest.update(line)
                if not line.strip():
                    continue
                try:
                    row = _parse_document(line)
                    if row["id"] in seen:
                        raise _CorpusError("duplicate id")
                except _CorpusError as exc:
                    raise _CorpusError(f"line {number}: {exc}") from exc
                seen.add(row["id"])
                # Some metadata records repeat the title as the abstract. A
                # title alone is never evidence.
                if row["text"].split() != row["title"].split():
                    yield row
        if not seen:
            raise _CorpusError("no documents")
        if digest.hexdigest() != self._digest:
            raise _CorpusError("file changed after startup")

    def _build(self) -> sqlite3.Connection:
        """Reuse a persistent index if configured, or build one in memory."""
        directory = index_directory()
        db: sqlite3.Connection | None = None
        if self._prepared_only:
            if directory is None:
                raise FileNotFoundError("No index directory")
            db = open_prepared(directory, self._index_key())
        elif directory is not None:
            db = open_index(directory, self._index_key(), self._fill)
        if db is None:
            # Every use happens under the lock, but in different worker threads.
            db = sqlite3.connect(":memory:", check_same_thread=False)
            try:
                self._fill(db)
            except BaseException:
                db.close()
                raise
        words = [term for (term,) in db.execute("SELECT term FROM words")]
        self._vocabulary = (sorted(words), sorted(word[::-1] for word in words))
        # Passage IDs count up from 1 without gaps.
        self._passage_count = db.execute("SELECT max(passage) FROM passages").fetchone()[0] or 0
        return db

    def _index_key(self) -> str:
        """Bind a stored index to everything that determines its content."""
        parts = [
            _LAYOUT_VERSION,
            INDEX_VERSION,
            self._passage_chars,
            self._digest,
            # Python's Unicode tables decide how words are folded.
            unicodedata.unidata_version,
        ]
        return sha256(json.dumps(parts).encode()).hexdigest()[:32]

    def _fill(self, db: sqlite3.Connection) -> None:
        db.executescript(
            """
            CREATE TABLE documents(
                doc INTEGER PRIMARY KEY, id TEXT, title TEXT, url TEXT, work TEXT,
                year INTEGER, license TEXT, authors TEXT);
            CREATE TABLE passages(
                passage INTEGER PRIMARY KEY, doc INTEGER, start INTEGER, "end" INTEGER,
                text TEXT);
            CREATE VIRTUAL TABLE terms USING fts5(
                body, about, content='', tokenize='unicode61');
            CREATE VIRTUAL TABLE vocabulary USING fts5vocab(terms, 'row');
            CREATE TABLE words(term TEXT);
            """
        )
        count = 0
        for doc, row in enumerate(self._documents(), start=1):
            db.execute(
                "INSERT INTO documents VALUES(?,?,?,?,?,?,?,?)",
                (
                    doc,
                    row["id"],
                    row["title"],
                    row["url"],
                    _work_key(row["url"]),
                    row["year"],
                    row["license"],
                    json.dumps(row["authors"]),
                ),
            )
            about = " ".join(
                _terms(
                    " ".join([row["title"], *row["authors"], str(row["year"]), row["field"]])
                )
            )
            for start, end in split_passages(row["text"], self._passage_chars):
                count += 1
                passage = row["text"][start:end]
                db.execute(
                    "INSERT INTO passages VALUES(?,?,?,?,?)", (count, doc, start, end, passage)
                )
                db.execute(
                    "INSERT INTO terms(rowid, body, about) VALUES(?,?,?)",
                    (count, " ".join(_terms(passage)), about),
                )
        # Listing the FTS vocabulary reads the whole index, so keep the result.
        db.execute("INSERT INTO words SELECT term FROM vocabulary")
        db.commit()

    def _index(self) -> sqlite3.Connection:
        if self._db is None:
            # Imported late so that the vector module can also run as a command.
            from abundance_research.adapters.passage_vectors import PassageVectors

            try:
                # Check the list first, because building the index takes longer.
                exclusions = load_exclusions(self._digest)
                db = self._build()
                if exclusions is not None:
                    try:
                        self._excluded = self._find_excluded(db, exclusions)
                    except BaseException:
                        db.close()
                        raise
            except (OSError, ValueError, sqlite3.Error) as exc:
                # Name the line, never the path or the document.
                safe = isinstance(exc, (_CorpusError, ExclusionError))
                reason = str(exc) if safe else type(exc).__name__
                logger.error("Local corpus rejected: %s", reason)
                raise self._unavailable(exc) from exc
            # Optional. Without matching vectors the search stays lexical.
            self._vectors = PassageVectors.open(
                db,
                self.observability_artifacts("")[0].version,
                encoder=self._embeddings,
                space=self._embeddings.space if self._embeddings else None,
                excluded=self._excluded,
            )
            self._exclusions = exclusions
            self._db = db
        return self._db

    def _find_excluded(
        self, db: sqlite3.Connection, exclusions: TextExclusions
    ) -> frozenset[int]:
        """Return all passages of listed documents after confirming their text.

        This runs once per process and does not read the corpus file again.
        """
        ids = list(exclusions.digests)
        documents = db.execute(
            f"SELECT doc, id FROM documents WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
        exclusions.confirm_count(len(documents))
        found: set[int] = set()

        def document_of(passage: int) -> int:
            query = "SELECT doc FROM passages WHERE passage=?"
            return db.execute(query, (passage,)).fetchone()[0]

        for doc, document_id in documents:
            # Passages follow the order of the documents, so no scan is needed.
            numbers = range(1, self._passage_count + 1)
            first = numbers[bisect_left(numbers, doc, key=document_of)]
            text = ""
            for passage, owner, start, part in db.execute(
                "SELECT passage, doc, start, text FROM passages WHERE passage>=? ORDER BY passage",
                (first,),
            ):
                if owner != doc:
                    break
                found.add(passage)
                # Passages overlap or leave out the space between sentences. The
                # frozen corpora contain no other whitespace. If one did, the
                # digest would differ and the corpus would be rejected.
                text += " " * (start - len(text))
                text += part[len(text) - start :]
            exclusions.confirm(document_id, text)
        logger.info("Excluded %d damaged texts from search", len(documents))
        return frozenset(found)

    def _related_terms(self, term: str) -> dict[str, float]:
        """Find index terms that share a word with one question term."""
        related = {term: 1.0}
        if len(term) < _MIN_PART_CHARS or not term.isalpha():
            return related
        for words, key, step in (
            (self._vocabulary[0], term, 1),
            (self._vocabulary[1], term[::-1], -1),
        ):
            place = bisect_left(words, key)
            # Cap very productive words. The nearest terms come first.
            for word in words[place : place + _MAX_RELATED_TERMS]:
                if not word.startswith(key):
                    break
                related.setdefault(word[::step], _INSIDE_COMPOUND)
            for size in range(_MIN_PART_CHARS, len(key)):
                part = key[:size]
                place = bisect_left(words, part)
                if place < len(words) and words[place] == part:
                    related.setdefault(part[::step], _PART_OF_QUESTION)
        return related

    @staticmethod
    def _question_terms(question: str) -> list[str]:
        words = _WORD.findall(unicodedata.normalize("NFKC", question))
        shouting = not any(word.islower() for word in words)
        terms = []
        for word in words:
            # "IT" and "US" are subjects, although "it" and "us" are not.
            acronym = word.isupper() and word.isalpha() and not shouting
            if acronym or word.lower() not in _FUNCTION_WORDS:
                terms += [term for term in _terms(word) if term not in _REQUEST_STEMS]
        return list(dict.fromkeys(terms))[:_MAX_QUERY_TERMS]

    def vector_version(self) -> str | None:
        """Check the local index and encoder before a run without sending a question."""
        with self._lock:
            self._index()
            return self._vectors.version if self._vectors is not None else None

    def exclusion_version(self) -> str | None:
        """Identify this corpus together with the applied list of damaged texts."""
        with self._lock:
            self._index()
            return self._exclusions.version if self._exclusions else None

    def status(self) -> CorpusStatus:
        """Open the corpus like a search and describe it without a question."""
        with self._lock:
            documents = self._index().execute("SELECT count(*) FROM documents").fetchone()[0]
            return CorpusStatus(
                documents=documents,
                vectors=self._vectors.version if self._vectors else None,
                exclusions=self._exclusions.version if self._exclusions else None,
            )

    def retrieve(self, question: str, *, limit: int = 5) -> list[PassageHit]:
        """Return at most one relevant passage per work, best match first."""
        return self._lookup(question, limit)

    def _lookup(
        self,
        question: str,
        limit: int,
        usage_key: str = "",
        cancelled: threading.Event | None = None,
    ) -> list[PassageHit]:
        if limit < 1:
            return []
        with self._lock:
            db = self._index()
            if cancelled is not None and cancelled.is_set():
                return []  # A waiting search must not pay for a stopped run.
            try:
                return self._retrieve(db, question, limit)
            except sqlite3.Error as exc:
                raise ResearchFailure(
                    FailureCode.PROVIDER_UNAVAILABLE,
                    "Die lokale Quellensuche ist fehlgeschlagen.",
                    cause=exc,
                ) from exc
            finally:
                # Read under the lock, before another search adds its own cost.
                if self._embeddings is not None:
                    self._usage[usage_key] = self._usage.get(usage_key, ModelUsage()).add(
                        self._embeddings.take_usage()
                    )
                    # A request that outlives its cancelled run is never drained.
                    while len(self._usage) > _MAX_USAGE_ENTRIES:
                        self._usage.pop(next(iter(self._usage)), None)

    def drain_usage(self, unit_id: str = "") -> ModelUsage:
        """Return and clear the embedding usage of one unit, or of direct calls."""
        return self._usage.pop(unit_id, ModelUsage())

    def _retrieve(self, db: sqlite3.Connection, question: str, limit: int) -> list[PassageHit]:
        ranked = self._ranked(db, question)
        if self._vectors is not None:
            from abundance_research.adapters.passage_vectors import fuse

            semantic = self._vectors.search(question)
            if semantic is None:
                # The question could not be encoded. Report the fallback too.
                self._vectors = None
            else:
                ranked = fuse(ranked, semantic)
        return self._hits(db, ranked, limit)

    def _ranked(self, db: sqlite3.Connection, question: str) -> list[tuple[int, float]]:
        """Return every sufficiently relevant passage ID with its score, best first."""

        def rows_with(column: str, terms: Sequence[str]) -> np.ndarray:
            """Return matching passages. One may occur more than once."""
            parts = []
            for first in range(0, len(terms), _TERMS_PER_QUERY):
                # Index terms are alphanumeric and quoted, never FTS operators.
                quoted = (f'"{term}"' for term in terms[first : first + _TERMS_PER_QUERY])
                query = f"{column} : ({' OR '.join(quoted)})"
                # One text is much cheaper than a Python object for every row.
                (found,) = db.execute(
                    "SELECT group_concat(rowid) FROM terms WHERE terms MATCH ?", (query,)
                ).fetchone()
                parts.append(np.fromstring(found or "", np.int64, sep=","))
            return np.concatenate(parts)

        # A broad question matches most passages. One slot per passage ID, which
        # count up from 1, needs far less time and memory than a dictionary.
        size = self._passage_count + 1
        support = np.zeros(size)
        neutral = np.zeros(size)
        matched = np.zeros(size, np.uint8)  # At most _MAX_QUERY_TERMS.
        level = np.zeros(size, np.uint8)  # Position in `factors`, 0 for no match.
        factors = np.array([0.0, _PART_OF_QUESTION, _INSIDE_COMPOUND, 1.0])
        total = 0.0
        terms = self._question_terms(question)
        for term in terms:
            related = self._related_terms(term)
            for position, factor in enumerate(factors.tolist()):
                group = [word for word, value in related.items() if value == factor]
                if group:
                    level[rows_with("body", group)] = position
            rows = np.flatnonzero(level)
            count = len(rows)
            weight = math.log(1 + (self._passage_count - count + 0.5) / (count + 0.5))
            total += weight
            support[rows] += weight * factors[level[rows]]
            matched[rows] += 1
            # A title, author or year in the question identifies a work. It is
            # neither support for the hit nor a gap in the passage.
            about = rows_with("about", list(related))
            # Adding to an index array counts a repeated passage only once.
            neutral[about[level[about] == 0]] += weight
            level[rows] = 0

        # Before ranking, so that damaged texts take no place.
        matched[list(self._excluded)] = 0
        rows = np.flatnonzero(matched >= max(1, min(2, len(terms))))
        rows = rows[support[rows] / (total - neutral[rows]) >= MIN_COVERAGE]
        # Equal scores keep the order of the passage IDs.
        rows = rows[np.argsort(-support[rows], kind="stable")]
        return list(zip(rows.tolist(), support[rows].tolist()))

    def _hits(
        self, db: sqlite3.Connection, ranked: Sequence[tuple[int, float]], limit: int
    ) -> list[PassageHit]:
        """Resolve ranked passage IDs and keep the first passage of each work."""
        hits: list[PassageHit] = []
        works: set[str] = set()
        for row, score in ranked:
            if len(hits) == limit:
                break
            (
                work, document_id, title, url, year, license_, authors, passage, start, end
            ) = db.execute(
                "SELECT d.work, d.id, d.title, d.url, d.year, d.license, d.authors, p.text, p.start, p.\"end\" "
                "FROM passages p JOIN documents d ON d.doc = p.doc WHERE p.passage = ?",
                (row,),
            ).fetchone()
            if work not in works:
                works.add(work)
                hits.append(
                    PassageHit(
                        document_id, title, url, year, license_, passage, start, end, score,
                        tuple(json.loads(authors)),
                    )
                )
        return hits

    async def search(self, unit: ResearchUnit, *, max_results: int) -> Sequence[EvidenceRecord]:
        """Search in a worker thread and return released passages only."""
        # Cancellation releases the run at once. A started index build may
        # finish in its thread, where the next search can reuse it.
        cancelled = threading.Event()
        try:
            hits = await asyncio.to_thread(
                self._lookup, unit.question, max_results, unit.id, cancelled
            )
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return [self._record(hit, unit) for hit in hits if is_released(hit)]

    def _record(self, hit: PassageHit, unit: ResearchUnit) -> EvidenceRecord:
        """Quote a released passage. Unreleased text must never become a record."""
        if not is_released(hit):
            raise ValueError("Unreleased passage")
        return EvidenceRecord(
            id=f"ev-{sha256(_work_key(hit.url).encode('utf-8')).hexdigest()[:20]}",
            title=hit.title.strip()[:500],
            url=hit.url,
            excerpt=hit.passage,
            relation=unit.relation,
            research_unit_id=unit.id,
            assessment=SourceAssessment(
                source_kind=SourceKind.SECONDARY,
                limitations=["Paraphrase written for this corpus. Verify the linked original."],
            ),
            metadata={
                "provider": self.name,
                "query": unit.question,
                "score": hit.score,
                "document_id": hit.document_id,
                "start": hit.start,
                "end": hit.end,
                "year": hit.year,
                "license": hit.license,
                "text_basis": "paraphrase",
            },
        )


PassageSource = LocalCorpusEvidenceSource | Callable[[], LocalCorpusEvidenceSource]


class PassagesAgent:
    """Search several corpora and release text only from editorial notes.

    Every other document becomes a lead, so its passage stays in this process.
    """

    name = "passages"
    origin = Origin.PASSAGES

    def __init__(self, sources: Sequence[PassageSource]) -> None:
        """Accept opened corpora or factories, which run on the first search."""
        if not sources:
            raise ValueError("At least one passage corpus is required")
        self._sources = list(sources)
        self._lock = threading.Lock()

    def _open(self, position: int) -> LocalCorpusEvidenceSource:
        with self._lock:
            source = self._sources[position]
            if not isinstance(source, LocalCorpusEvidenceSource):
                source = self._sources[position] = source()
            return source

    def _opened(self) -> list[tuple[int, LocalCorpusEvidenceSource]]:
        return [
            (number, source)
            for number, source in enumerate(self._sources, start=1)
            if isinstance(source, LocalCorpusEvidenceSource)
        ]

    def vector_versions(self) -> list[str | None]:
        """Open every corpus and name its active vectors, without a paid request.

        None stands for a corpus that is unavailable or searches words only.
        """
        versions: list[str | None] = []
        for position in range(len(self._sources)):
            try:
                versions.append(self._open(position).vector_version())
            except Exception as exc:
                logger.warning("Passage corpus %d failed: %s", position + 1, type(exc).__name__)
                versions.append(None)
        return versions

    def status(self) -> list[CorpusStatus | None]:
        """Open and describe every corpus, without a paid request.

        None stands for a corpus that is unavailable.
        """
        found: list[CorpusStatus | None] = []
        for position in range(len(self._sources)):
            try:
                found.append(self._open(position).status())
            except Exception as exc:
                logger.warning("Passage corpus %d failed: %s", position + 1, type(exc).__name__)
                found.append(None)
        return found

    def drain_usage(self, unit_id: str = "") -> ModelUsage:
        """Return and clear the embedding usage of one unit across all corpora."""
        usage = ModelUsage()
        for _, source in self._opened():
            usage = usage.add(source.drain_usage(unit_id))
        return usage

    def observability_artifacts(self, model_alias: str) -> tuple[ArtifactRevision, ...]:
        """Name every opened corpus. Later ones carry their position."""
        return tuple(
            item if number == 1 else item.model_copy(update={"name": f"{item.name}-{number}"})
            for number, source in self._opened()
            for item in source.observability_artifacts(model_alias)
        )

    async def search(self, unit: ResearchUnit, *, max_results: int) -> TrackResult:
        """Search with the planned query and the facet in the inquiry's language."""
        cancelled = threading.Event()
        try:
            hits = await asyncio.to_thread(self._collect, unit, max_results, cancelled)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        result = TrackResult()
        for key, source, hit in hits:
            if is_released(hit):
                record = source._record(hit, unit)
                result.evidence.append(
                    record.model_copy(update={"origins": [self.origin], "work_key": key})
                )
                continue
            lead = bibliographic_lead(
                unit,
                self.origin,
                document_id=hit.document_id,
                title=hit.title,
                authors=hit.authors,
                year=hit.year,
                url=hit.url,
            )
            if lead is not None:
                result.leads.append(lead)
        return result

    def _collect(
        self, unit: ResearchUnit, limit: int, cancelled: threading.Event
    ) -> list[tuple[str, LocalCorpusEvidenceSource, PassageHit]]:
        """Alternate between corpora and keep one hit per work."""
        questions = list(dict.fromkeys(q for q in (unit.question, unit.intent) if q.strip()))
        rankings = []
        for position in range(len(self._sources)):
            try:
                source = self._open(position)
                lists = [source._lookup(q, limit, unit.id, cancelled) for q in questions]
            except Exception as exc:
                # Another corpus may still answer. Name no path and no content.
                logger.warning("Passage corpus %d failed: %s", position + 1, type(exc).__name__)
                continue
            rankings.append([(source, hit) for hit in _alternate(lists)])
        if not rankings:
            raise ResearchFailure(
                FailureCode.CONFIGURATION, "Die lokale Passagensuche ist nicht verfügbar."
            )
        found: dict[str, tuple[LocalCorpusEvidenceSource, PassageHit]] = {}
        for source, hit in _alternate(rankings):
            key = _identity(hit.document_id, hit.url, hit.title, hit.year)
            known = found.get(key)
            # A released note replaces a lead to the same work.
            if known is None or (is_released(hit) and not is_released(known[1])):
                found[key] = (source, hit)
        return [(key, source, hit) for key, (source, hit) in found.items()][:limit]


def _alternate(rankings: Sequence[Sequence[Any]]) -> list[Any]:
    return [item for rank in zip_longest(*rankings) for item in rank if item is not None]
