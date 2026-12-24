"""Add optional multilingual passage retrieval to the local corpus index.

Vectors are built only by the explicit command below. By default, building,
opening and searching use local files and never contact a network service. The
OpenRouter provider must be chosen for building and again for searching.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sqlite3
import sys
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

import numpy as np

from abundance_research.scholar_multilingual import DIMENSIONS, REVISION, Encoder

logger = logging.getLogger(__name__)

MAX_TOKENS = 512
# E5 scores every text pair highly, and by a different amount in each language.
# A passage's average similarity to these unrelated questions removes that offset.
REFERENCES = (
    "Wie entstehen Erdbeben an tektonischen Plattengrenzen?",
    "Welche Faktoren beeinflussen die Wahlbeteiligung?",
    "Wie lässt sich Beton klimafreundlicher herstellen?",
    "Welche Verfahren erkennen gefälschte Banknoten?",
    "Wie verändert Musikunterricht die Lesefähigkeit?",
    "Was bestimmt die Lebensdauer von Lithiumbatterien?",
    "Wie wirken Zölle auf den Außenhandel?",
    "Welche Rolle spielten Klöster im Mittelalter?",
    "Wie genau sind Wettervorhersagen für zehn Tage?",
    "Welche Pflanzen wachsen auf salzigen Böden?",
    "Wie werden Primzahlen in der Kryptografie genutzt?",
    "Was beeinflusst die Preise von Lebensmitteln?",
    "Wie orientieren sich Zugvögel?",
    "Welche Materialien leiten Strom ohne Widerstand?",
    "Wie lernen Kinder zwei Sprachen gleichzeitig?",
    "Wodurch entstehen Staus auf Autobahnen?",
    "Wie altern historische Gemälde?",
    "Welche Methoden messen soziale Ungleichheit?",
    "Wie lassen sich Mikroplastikpartikel aus Wasser entfernen?",
    "Wie stabil sind die Umlaufbahnen von Asteroiden?",
    "Welche Folgen hat Lärm für die Konzentration?",
    "Wie verbreiten sich Gerüchte in sozialen Netzwerken?",
    "Was macht ein gerechtes Steuersystem aus?",
    "Wie funktionieren optische Sensoren?",
)
# Cosine similarity above that average. See docs/rag-vectors.md for the data.
MIN_LEAD = 0.10
RRF_K = 60
REFERENCE_KEY = hashlib.sha256("\n".join(REFERENCES).encode()).hexdigest()[:8]
# Increase the last number when the encoding or the file layout changes.
VERSION = f"e5-{REVISION[:10]}-passage-{MAX_TOKENS}-{REFERENCE_KEY}-v1"
_CHUNK = 256
# Passages encoded again before finished vectors are reused.
_SAMPLES = 64
_PASSAGES = "SELECT passage, text FROM passages ORDER BY passage"

Ranking = list[tuple[int, float]]


class EmbeddingError(ValueError):
    """An embedding failure whose message is safe to log."""


@dataclass(frozen=True)
class VectorSpace:
    """Keep vectors, limits and file names of different models apart."""

    version: str
    dimensions: int
    min_lead: float
    batch: int = 1  # Texts per encoder call while building.

    @property
    def columns(self) -> int:
        """Add one column that holds the negative average."""
        return self.dimensions + 1


def _local_space() -> VectorSpace:
    return VectorSpace(VERSION, DIMENSIONS, MIN_LEAD)


def _reason(exc: Exception) -> str:
    return str(exc) if isinstance(exc, EmbeddingError) else type(exc).__name__


class TextEncoder(Protocol):
    """Encode texts as unit vectors with the prefixes E5 expects."""

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Return one row per text."""
        ...


def vector_directory() -> Path:
    """Locate the private vector cache outside the repository."""
    default = Path.home() / ".cache/abundance/rag-vectors"
    return Path(os.getenv("RAG_VECTOR_DIR", "").strip() or default)


def _encoder() -> TextEncoder:
    encoder = Encoder()
    # The title index stops at 80 tokens, which would drop most of a passage.
    encoder.tokenizer.enable_truncation(max_length=MAX_TOKENS)
    return encoder


def _key(corpus_version: str, version: str) -> str:
    text = json.dumps([version, corpus_version])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def _location(
    db: sqlite3.Connection,
    corpus_version: str,
    directory: Path,
    space: VectorSpace | None = None,
) -> tuple[Path, int]:
    """Bind the file name to the corpus, the splitter output and the model."""
    digest = hashlib.sha256()
    size = 0
    for size, (passage, text) in enumerate(db.execute(_PASSAGES), start=1):
        if passage != size:
            raise ValueError("Passage ids must count up from 1")
        digest.update(hashlib.sha256(text.encode()).digest())
    key = _key(corpus_version, (space or _local_space()).version)
    return directory / f"{key}-{digest.hexdigest()[:24]}.f32", size


def _read(path: Path, size: int, space: VectorSpace) -> np.ndarray:
    """Map a complete file and reject damaged rows before they can rank."""
    if size == 0 or path.stat().st_size != size * space.columns * 4:
        raise ValueError("Incomplete passage vectors")
    matrix = np.memmap(path, np.float32, "r", shape=(size, space.columns))
    for start in range(0, size, 8192):
        block = matrix[start : start + 8192]
        norms = np.linalg.norm(block[:, : space.dimensions], axis=1)
        # The comparison is also false for NaN and infinity.
        if (
            not (np.abs(norms - 1) < 1e-3).all()
            or not (np.abs(block[:, -1]) <= 1.001).all()
        ):
            raise ValueError("Invalid passage vectors")
    return matrix


def require_prefix(prefix: Path, corpus: Path) -> None:
    """Require that the corpus starts with all bytes of the other file."""
    last = b""
    with prefix.open("rb") as old, corpus.open("rb") as new:
        while block := old.read(1 << 20):
            if new.read(len(block)) != block:
                raise EmbeddingError("The corpus does not start with the given prefix")
            last = block[-1:]
        # An unfinished line could continue as a different document.
        if last != b"\n":
            raise EmbeddingError("The prefix must end with a complete line")
        if not new.read(1):
            raise EmbeddingError("The corpus contains nothing after the prefix")


def _find_prefix(
    db: sqlite3.Connection, prefix_version: str, directory: Path, space: VectorSpace
) -> np.ndarray:
    """Map finished vectors that belong to the first passages of this index.

    The file name binds them to the prefix corpus, the index version, the model
    and every passage text in order. The digest is computed from the new index,
    so another splitter or order cannot match.
    """
    row_bytes = space.columns * 4
    key = _key(prefix_version, space.version)
    sizes = {path: path.stat().st_size for path in directory.glob(f"{key}-*.f32")}
    if not sizes:
        raise EmbeddingError("The prefix has no finished vectors for this model and index")
    names = {path.name: path for path in sizes}
    counts = {size // row_bytes for size in sizes.values()}
    digest = hashlib.sha256()
    for count, (_, text) in enumerate(db.execute(_PASSAGES), start=1):
        digest.update(hashlib.sha256(text.encode()).digest())
        if count not in counts:
            continue
        if path := names.get(f"{key}-{digest.hexdigest()[:24]}.f32"):
            try:
                return _read(path, count, space)
            except ValueError as exc:
                raise EmbeddingError("The vectors of the prefix are damaged") from exc
    raise EmbeddingError("The vectors of the prefix do not match its passages")


def _check_prefix(
    db: sqlite3.Connection,
    matrix: np.ndarray,
    average: np.ndarray,
    encoder: TextEncoder,
) -> None:
    """Compare every stored average and a sample of newly encoded passages."""
    for start in range(0, len(matrix), 8192):
        block = matrix[start : start + 8192]
        if not (np.abs(block[:, :-1] @ average + block[:, -1]) < 1e-5).all():
            raise EmbeddingError("The vectors of the prefix are damaged")
    rows = np.unique(np.linspace(0, len(matrix) - 1, _SAMPLES, dtype=int))
    for row in rows:
        (text,) = db.execute(
            "SELECT text FROM passages WHERE passage=?", (int(row) + 1,)
        ).fetchone()
        # A different runtime or processor may round differently. Then a new
        # build would not reproduce these vectors either.
        if not np.array_equal(encoder.encode([text])[0], matrix[row, :-1]):
            raise EmbeddingError("The local model does not reproduce the prefix vectors")


def _copy_prefix(
    stream: BinaryIO, partial: Path, done: int, matrix: np.ndarray, space: VectorSpace
) -> int:
    """Continue an unfinished file with stored vectors and return its rows."""
    if done:
        started = np.memmap(partial, np.float32, "r", shape=(done, space.columns))
        for start in range(0, min(done, len(matrix)), 8192):
            ours = started[start : start + 8192]
            stored = matrix[start : start + len(ours)]
            if not np.array_equal(ours[: len(stored), :-1], stored[:, :-1]):
                raise EmbeddingError(
                    "An unfinished build contains other vectors. Nothing was changed"
                )
    for start in range(done, len(matrix), 8192):
        stream.write(matrix[start : start + 8192].tobytes())
    stream.flush()
    return max(done, len(matrix))


def build_vectors(
    db: sqlite3.Connection,
    corpus_version: str,
    *,
    directory: Path | None = None,
    encoder: TextEncoder | None = None,
    space: VectorSpace | None = None,
    workers: int = 4,
    prefix_version: str | None = None,
) -> Path:
    """Encode all passages, resume after an interruption and publish atomically.

    With `prefix_version`, the finished local vectors of that corpus are copied
    if they belong to the first passages. Any doubt raises an error.
    """
    import fcntl  # Unix only. Searching must also work on Windows.

    directory = directory or vector_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    space = space or _local_space()
    if prefix_version is not None and space != _local_space():
        raise EmbeddingError("Only local vectors can be reused")
    row_bytes = space.columns * 4
    target, size = _location(db, corpus_version, directory, space)
    if target.is_file():
        try:
            _read(target, size, space)
            return target
        except ValueError:
            logger.warning("Rebuilding invalid passage vectors")
    if size == 0:
        raise ValueError("The corpus has no passages")
    reused = None
    if prefix_version is not None:
        reused = _find_prefix(db, prefix_version, directory, space)
    encoder = encoder or _encoder()
    # Quantized E5 scores shift slightly with the batch. Single texts keep every
    # local vector independent of its neighbors, and threads recover the speed.
    encode, step = encoder.encode, space.batch
    references = np.concatenate(
        [
            encode(list(REFERENCES[i : i + step]), query=True)
            for i in range(0, len(REFERENCES), step)
        ]
    )
    average = references.mean(axis=0)
    if reused is not None:
        _check_prefix(db, reused, average, encoder)
        # The last chunk was shorter than it is now, and the rounding of the
        # stored average depends on that. Encode those few passages again.
        reused = reused[: len(reused) // _CHUNK * _CHUNK]
    partial = target.with_suffix(".partial")
    with partial.open("ab") as stream, ThreadPoolExecutor(workers) as pool:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another process is building these vectors") from exc
        done = min(stream.tell() // row_bytes, size)
        stream.truncate(done * row_bytes)
        if reused is not None:
            before = done
            done = _copy_prefix(stream, partial, done, reused, space)
            logger.info("Reused %d of %d passages", done - before, size)
        rows = db.execute(_PASSAGES + " LIMIT -1 OFFSET ?", (done,))
        while chunk := rows.fetchmany(_CHUNK):
            texts = [text for _, text in chunk]
            groups = [texts[i : i + step] for i in range(0, len(texts), step)]
            vectors = np.concatenate(list(pool.map(encode, groups)))
            block = np.column_stack([vectors, -(vectors @ average)])
            stream.write(block.astype(np.float32).tobytes())
            stream.flush()
            done += len(chunk)
            logger.info("Encoded %d of %d passages", done, size)
        os.fsync(stream.fileno())
        try:
            _read(partial, size, space)
        except ValueError:
            partial.unlink()
            raise
        partial.replace(target)
    return target


class PassageVectors:
    """Search passage vectors that belong to one exact lexical index."""

    def __init__(
        self,
        matrix: np.ndarray,
        encoder: TextEncoder,
        space: VectorSpace,
        excluded: Iterable[int] = (),
    ) -> None:
        """Use `open` to obtain validated vectors."""
        self._excluded = np.fromiter(excluded, np.int64) - 1
        self.version = space.version
        self._min_lead = space.min_lead
        self._matrix = matrix
        self._encoder = encoder

    @classmethod
    def open(
        cls,
        db: sqlite3.Connection,
        corpus_version: str,
        *,
        directory: Path | None = None,
        encoder: TextEncoder | None = None,
        space: VectorSpace | None = None,
        excluded: Iterable[int] = (),
    ) -> PassageVectors | None:
        """Return matching vectors, or None so that lexical search continues alone.

        Excluded passages stay in the file, but no search returns them.
        """
        try:
            space = space or _local_space()
            directory = directory or vector_directory()
            # Checking the exact file name reads every passage, which can take
            # minutes. Skip that if no file for this corpus and model exists.
            key = _key(corpus_version, space.version)
            if not any(directory.glob(f"{key}-*.f32")):
                return None
            path, size = _location(db, corpus_version, directory, space)
            if not path.is_file():
                return None
            matrix = _read(path, size, space)
            return cls(matrix, encoder or _encoder(), space, excluded)
        # The optional runtime raises its own exception types.
        except Exception as exc:
            logger.warning("Passage vectors disabled: %s", _reason(exc))
            return None

    def search(self, question: str, *, limit: int = 50) -> Ranking | None:
        """Return passages above the minimum lead, or None if encoding failed."""
        if limit < 1 or not question.strip():
            return []
        try:
            vector = self._encoder.encode([question], query=True)[0]
        except Exception as exc:
            logger.warning("Passage vector search failed: %s", _reason(exc))
            return None
        # The appended one adds each passage's stored negative average.
        lead = np.einsum(
            "ij,j->i", self._matrix, np.append(vector, 1).astype(np.float32)
        )
        # Before ranking, so that they take no place from other passages.
        lead[self._excluded] = -np.inf
        rows = np.flatnonzero(lead >= self._min_lead)
        best = rows[np.argsort(-lead[rows], kind="stable")][:limit]
        return [(int(row) + 1, float(lead[row])) for row in best]


def fuse(
    lexical: Iterable[tuple[int, float]], semantic: Iterable[tuple[int, float]]
) -> Ranking:
    """Combine two accepted rankings by position with reciprocal rank fusion.

    Each input must already meet its own minimum. Fusion only orders evidence
    and never admits a passage that both searches rejected.
    """
    scores: dict[int, float] = {}
    for ranking in (lexical, semantic):
        for rank, (passage, _) in enumerate(ranking, start=1):
            scores[passage] = scores.get(passage, 0.0) + 1 / (RRF_K + rank)
    # Python's sort is stable, so a tie keeps the lexical result first.
    return sorted(scores.items(), key=lambda item: -item[1])


def _build_remote(db: sqlite3.Connection, version: str, max_cost_usd: float) -> Path:
    """Send editorial notes to OpenRouter after checking origin and cost."""
    from abundance_research.adapters.openrouter_embeddings import (
        OpenRouterEncoder,
        cost_bound,
    )

    if db.execute(
        "SELECT 1 FROM documents WHERE license != 'original-note' LIMIT 1"
    ).fetchone():
        raise EmbeddingError("Only corpora of original notes may be sent to OpenRouter")
    bound = sum(cost_bound(text, query=True) for text in REFERENCES)
    bound += sum(cost_bound(text) for _, text in db.execute(_PASSAGES))
    # Written this way, NaN is rejected as well.
    if not bound <= max_cost_usd < float("inf"):
        raise EmbeddingError(f"The build may cost up to {bound:.6f} USD. Nothing was sent.")
    encoder = OpenRouterEncoder(
        os.environ.get("OPENROUTER_API_KEY", ""),
        timeout_seconds=30.0,
        max_cost_usd=max_cost_usd,
    )
    try:
        return build_vectors(db, version, encoder=encoder, space=encoder.space, workers=1)
    finally:
        usage = encoder.take_usage()
        cost = "unknown" if usage.cost_usd is None else f"{usage.cost_usd:.8f} USD"
        logger.info(
            "%d requests, %d tokens, cost %s", usage.model_calls, usage.input_tokens, cost
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Build vectors for one corpus with local model files or, if asked, OpenRouter."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, help="JSONL corpus of the local search")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--provider", choices=("local", "openrouter"), default="local")
    parser.add_argument(
        "--max-cost-usd", type=float, help="Required limit for the openrouter provider"
    )
    parser.add_argument(
        "--reuse-prefix",
        type=Path,
        metavar="CORPUS",
        help="Copy finished local vectors of a corpus with which this one starts",
    )
    args = parser.parse_args(argv)
    remote = args.provider == "openrouter"
    if remote != (args.max_cost_usd is not None):
        parser.error("--provider openrouter and --max-cost-usd belong together")
    if remote and args.reuse_prefix:
        parser.error("--reuse-prefix works only with local vectors")
    from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
    from abundance_research.application.errors import ResearchFailure

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        source = LocalCorpusEvidenceSource(args.corpus)
        version = source.observability_artifacts("")[0].version
        prefix_version = None
        if args.reuse_prefix:
            require_prefix(args.reuse_prefix, args.corpus)
            prefix = LocalCorpusEvidenceSource(args.reuse_prefix)
            prefix_version = prefix.observability_artifacts("")[0].version
        with source._lock:
            db = source._index()
            if remote:
                path = _build_remote(db, version, args.max_cost_usd)
            else:
                path = build_vectors(
                    db, version, workers=args.workers, prefix_version=prefix_version
                )
    except ImportError:
        parser.error(
            'Install the optional packages with pip install -e ".[multilingual]"'
        )
    except (OSError, ValueError, ResearchFailure) as exc:
        parser.error(str(exc))
    sys.stdout.write(f"{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
