"""Add optional multilingual passage retrieval to the local corpus index.

Vectors are built only by the explicit command below. Opening and searching
them reads pinned local files and never contacts a network service.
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
from pathlib import Path
from typing import Protocol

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
_REFERENCE_KEY = hashlib.sha256("\n".join(REFERENCES).encode()).hexdigest()[:8]
# Increase the last number when the encoding or the file layout changes.
VERSION = f"e5-{REVISION[:10]}-passage-{MAX_TOKENS}-{_REFERENCE_KEY}-v1"
_COLUMNS = DIMENSIONS + 1  # The last column holds the negative average.
_ROW_BYTES = _COLUMNS * 4
_CHUNK = 256
_PASSAGES = "SELECT passage, text FROM passages ORDER BY passage"

Ranking = list[tuple[int, float]]


class TextEncoder(Protocol):
    """Encode texts as unit vectors with the prefixes E5 expects."""

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Return one row per text."""
        ...


def vector_directory() -> Path:
    """Locate the private vector cache outside the repository."""
    default = Path.home() / ".cache/abundance/rag-vectors"
    return Path(os.getenv("RAG_VECTOR_DIR", default))


def _encoder() -> TextEncoder:
    encoder = Encoder()
    # The title index stops at 80 tokens, which would drop most of a passage.
    encoder.tokenizer.enable_truncation(max_length=MAX_TOKENS)
    return encoder


def _key(corpus_version: str) -> str:
    return hashlib.sha256(json.dumps([VERSION, corpus_version]).encode()).hexdigest()[
        :24
    ]


def _location(
    db: sqlite3.Connection, corpus_version: str, directory: Path
) -> tuple[Path, int]:
    """Bind the file name to the corpus, the splitter output and the model."""
    digest = hashlib.sha256()
    size = 0
    for size, (passage, text) in enumerate(db.execute(_PASSAGES), start=1):
        if passage != size:
            raise ValueError("Passage ids must count up from 1")
        digest.update(hashlib.sha256(text.encode()).digest())
    return directory / f"{_key(corpus_version)}-{digest.hexdigest()[:24]}.f32", size


def _read(path: Path, size: int) -> np.ndarray:
    """Map a complete file and reject damaged rows before they can rank."""
    if size == 0 or path.stat().st_size != size * _ROW_BYTES:
        raise ValueError("Incomplete passage vectors")
    matrix = np.memmap(path, np.float32, "r", shape=(size, _COLUMNS))
    for start in range(0, size, 8192):
        block = matrix[start : start + 8192]
        norms = np.linalg.norm(block[:, :DIMENSIONS], axis=1)
        # The comparison is also false for NaN and infinity.
        if (
            not (np.abs(norms - 1) < 1e-3).all()
            or not (np.abs(block[:, -1]) <= 1.001).all()
        ):
            raise ValueError("Invalid passage vectors")
    return matrix


def build_vectors(
    db: sqlite3.Connection,
    corpus_version: str,
    *,
    directory: Path | None = None,
    encoder: TextEncoder | None = None,
    workers: int = 4,
) -> Path:
    """Encode all passages, resume after an interruption and publish atomically."""
    import fcntl  # Unix only. Searching must also work on Windows.

    directory = directory or vector_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target, size = _location(db, corpus_version, directory)
    if target.is_file():
        try:
            _read(target, size)
            return target
        except ValueError:
            logger.warning("Rebuilding invalid passage vectors")
    if size == 0:
        raise ValueError("The corpus has no passages")
    encoder = encoder or _encoder()
    # Quantized E5 scores shift slightly with the batch. Single texts keep every
    # vector independent of its neighbors, and threads recover the speed.
    encode = encoder.encode
    references = np.concatenate([encode([text], query=True) for text in REFERENCES])
    average = references.mean(axis=0)
    partial = target.with_suffix(".partial")
    with partial.open("ab") as stream, ThreadPoolExecutor(workers) as pool:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another process is building these vectors") from exc
        done = min(stream.tell() // _ROW_BYTES, size)
        stream.truncate(done * _ROW_BYTES)
        rows = db.execute(_PASSAGES + " LIMIT -1 OFFSET ?", (done,))
        while chunk := rows.fetchmany(_CHUNK):
            vectors = np.concatenate(
                list(pool.map(lambda row: encode([row[1]]), chunk))
            )
            block = np.column_stack([vectors, -(vectors @ average)])
            stream.write(block.astype(np.float32).tobytes())
            stream.flush()
            done += len(chunk)
            logger.info("Encoded %d of %d passages", done, size)
        os.fsync(stream.fileno())
        try:
            _read(partial, size)
        except ValueError:
            partial.unlink()
            raise
        partial.replace(target)
    return target


class PassageVectors:
    """Search passage vectors that belong to one exact lexical index."""

    version = VERSION

    def __init__(self, matrix: np.ndarray, encoder: TextEncoder) -> None:
        """Use `open` to obtain validated vectors."""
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
    ) -> PassageVectors | None:
        """Return matching vectors, or None so that lexical search continues alone."""
        try:
            path, size = _location(db, corpus_version, directory or vector_directory())
            if not path.is_file():
                return None
            return cls(_read(path, size), encoder or _encoder())
        # The optional runtime raises its own exception types.
        except Exception as exc:
            logger.warning("Passage vectors disabled: %s", type(exc).__name__)
            return None

    def search(self, question: str, *, limit: int = 50) -> Ranking | None:
        """Return passages above the minimum lead, or None if encoding failed."""
        if limit < 1 or not question.strip():
            return []
        try:
            vector = self._encoder.encode([question], query=True)[0]
        except Exception as exc:
            logger.warning("Passage vector search failed: %s", type(exc).__name__)
            return None
        # The appended one adds each passage's stored negative average.
        lead = np.einsum(
            "ij,j->i", self._matrix, np.append(vector, 1).astype(np.float32)
        )
        rows = np.flatnonzero(lead >= MIN_LEAD)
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


def main(argv: Sequence[str] | None = None) -> int:
    """Build vectors for one corpus from model files that are already present."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, help="JSONL corpus of the local search")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 17))
    args = parser.parse_args(argv)
    from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
    from abundance_research.application.errors import ResearchFailure

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        source = LocalCorpusEvidenceSource(args.corpus)
        version = source.observability_artifacts("")[0].version
        with source._lock:
            path = build_vectors(source._index(), version, workers=args.workers)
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
