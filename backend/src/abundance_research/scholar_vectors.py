"""Train local latent semantic indexing vectors and query them without pickles."""

from __future__ import annotations

import json
import logging
import mmap
import os
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from threading import Event

import numpy as np

# A smaller matrix is scanned faster than anyone notices, even from disk.
LARGE = 250_000
_BLOCK = 2048
# Generous for float32 sums over a few hundred products of unit vectors.
_ROUNDING = 1e-4

_WORD = re.compile(r"(?u)\b\w\w+\b")


def train_vectors(documents: list[str], directory: Path) -> None:
    """Fit TF-IDF and truncated SVD on a bounded deterministic sample."""
    from sklearn.decomposition import TruncatedSVD  # type: ignore[import-untyped]
    from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-untyped]
    from sklearn.preprocessing import normalize  # type: ignore[import-untyped]
    from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

    # Sample throughout the file even when the import is grouped by discipline.
    indices = np.linspace(0, len(documents) - 1, min(len(documents), 30000), dtype=int)
    vectorizer = TfidfVectorizer(
        token_pattern=_WORD.pattern,
        stop_words="english",
        max_features=30000,
        dtype=np.float32,
    )
    try:
        sample = vectorizer.fit_transform(documents[i] for i in indices)
    except ValueError as exc:
        if "empty vocabulary" not in str(exc):
            raise
        return
    if min(sample.shape) < 3:
        return
    dimensions = min(128, sample.shape[1] - 1, max(2, len(indices) // 5))
    with threadpool_limits(limits=1):
        model = TruncatedSVD(n_components=dimensions, random_state=42, n_iter=5)
        model.fit(sample)
        # A query needs only a sum of the corresponding IDF-weighted term
        # projections and L2 normalization. No executable model files.
        terms = model.components_.T * vectorizer.idf_[:, None]
        np.save(directory / "terms.npy", terms)
        (directory / "vocabulary.json").write_text(
            json.dumps(vectorizer.get_feature_names_out().tolist()), encoding="utf-8"
        )
        matrix = np.lib.format.open_memmap(
            directory / "documents.npy",
            mode="w+",
            dtype=np.float32,
            shape=(len(documents), terms.shape[1]),
        )
        for start in range(0, len(documents), 4096):
            batch = vectorizer.transform(documents[start : start + 4096])
            matrix[start : start + batch.shape[0]] = normalize(model.transform(batch))
        matrix.flush()


class Vectors:
    """Search memory-mapped, unit-normalized document embeddings."""

    def __init__(self, directory: Path) -> None:
        """Load numeric arrays and a plain JSON vocabulary."""
        self.vocabulary: dict[str, int] = {}
        self.documents: np.ndarray | None = None
        if (directory / "documents.npy").exists():
            words = json.loads((directory / "vocabulary.json").read_text("utf-8"))
            self.vocabulary = {word: i for i, word in enumerate(words)}
            self.terms = np.load(directory / "terms.npy", mmap_mode="r")
            self.documents = np.load(directory / "documents.npy", mmap_mode="r")

    def vector(self, query: str | int) -> np.ndarray | None:
        """Embed a text query, or look up the vector of an indexed paper."""
        if self.documents is None:
            return None
        if isinstance(query, int):
            return np.array(self.documents[query])
        words = Counter(_WORD.findall(query.lower()))
        vector = np.zeros(self.documents.shape[1], dtype=np.float32)
        for word, count in words.items():
            if word in self.vocabulary:
                vector += count * self.terms[self.vocabulary[word]]
        norm = np.linalg.norm(vector)
        if norm < 1e-6:
            return None
        vector /= norm
        return vector

    def similarities(self, query: str | int) -> np.ndarray | None:
        """Compute cosine similarity to a text query or indexed paper."""
        vector = self.vector(query)
        if vector is None or self.documents is None:
            return None
        # Avoid starting a BLAS thread pool for every incoming request.
        return np.einsum("ij,j->i", self.documents, vector)


def closest(
    scores: np.ndarray, rows: np.ndarray, least: float, k: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return the k best rows and their scores. Equal scores keep row order."""
    keep = scores >= least
    scores, rows = scores[keep], rows[keep]
    if len(rows) > k:
        keep = scores >= np.partition(scores, len(rows) - k)[len(rows) - k]
        scores, rows = scores[keep], rows[keep]
    order = np.lexsort((rows, -scores))[:k]
    return rows[order], scores[order]


def _container_memory(root: Path) -> float:
    """Return what the strictest cgroup limit of this process still allows."""
    free = float("inf")
    try:
        groups = (root / "proc/self/cgroup").read_text("utf-8").splitlines()
    except OSError:
        return free
    for line in groups:
        _, controllers, name = line.split(":", 2)
        if not controllers:  # Version 2
            base = root / "sys/fs/cgroup"
            files = "memory.max", "memory.current", "inactive_file"
        elif "memory" in controllers.split(","):  # Version 1
            base = root / "sys/fs/cgroup/memory"
            files = (
                "memory.limit_in_bytes",
                "memory.usage_in_bytes",
                "total_inactive_file",
            )
        else:
            continue
        # A parent may be stricter. Inside a container, the name can also be
        # that of the host, while the container's own group is the mount point.
        group = PurePosixPath("/", name)
        for folder in (group, *group.parents):
            directory = base / folder.relative_to("/")
            try:
                limit = int((directory / files[0]).read_text("ascii"))
                used = int((directory / files[1]).read_text("ascii"))
                stat = (directory / "memory.stat").read_text("ascii")
            except (OSError, ValueError):
                continue  # No such group, or "max" for no limit.
            # The kernel drops cached files before it refuses memory.
            cached = re.search(rf"^{files[2]} (\d+)$", stat, re.MULTILINE)
            free = min(free, limit - used + (int(cached[1]) if cached else 0))
    return free


def _available_memory(root: Path = Path("/")) -> float:
    """Return the memory left on the host and in this container."""
    try:
        info = (root / "proc/meminfo").read_text("ascii")
    except OSError:
        info = ""
    match = re.search(r"MemAvailable:\s+(\d+) kB", info)
    host = int(match[1]) * 1024 if match else float("inf")
    return min(host, _container_memory(root))


class Shortlist:
    """Find exact nearest neighbors without reading the whole matrix per query.

    The matrix is larger than the page cache that a busy machine can spare, so
    every scan may read it from disk again. A copy with one byte per value stays
    in process memory. Its rounding error is known for every row. Only rows
    that could still reach the result are scored with the original vectors.
    """

    def __init__(self, documents: np.ndarray) -> None:
        """Block searches until `load` or `release`, called by another thread."""
        self.documents = documents
        self._ready = Event()
        self._codes: np.ndarray | None = None

    def load(self) -> None:
        """Compress the matrix once, block by block. Otherwise scans continue."""
        logger = logging.getLogger(__name__)
        need = (self.documents.size + 8 * len(self.documents)) / 1e9
        try:
            if need > _available_memory() / 2e9:
                logger.warning("Not enough free memory for %.1f GB of vectors", need)
            else:
                self._compress()
                logger.info("Vector shortlist uses %.1f GB of memory", need)
        except (MemoryError, OSError) as exc:
            logger.warning("Vector shortlist unavailable: %s", type(exc).__name__)
        finally:
            self.release()

    def release(self) -> None:
        """Let waiting searches continue. Without a copy, they scan the matrix."""
        self._ready.set()

    def _compress(self) -> None:
        size, dimensions = self.documents.shape
        codes = np.empty((size, dimensions), np.int8)
        self._scale = np.empty(size, np.float32)
        self._error = np.empty(size, np.float32)
        for start, block in self._blocks():
            part = slice(start, start + len(block))
            scale = np.maximum(block.max(axis=1), -block.min(axis=1)) / 127
            scale[scale == 0] = 1
            rounded = np.rint(block / scale[:, None])
            codes[part] = rounded
            self._scale[part] = scale
            rounded *= scale[:, None]
            rounded -= block
            self._error[part] = np.sqrt(np.einsum("ij,ij->i", rounded, rounded))
        # From now on, only scattered rows of the original are read.
        mapped = self.documents.base
        if isinstance(mapped, mmap.mmap) and hasattr(mapped, "madvise"):
            mapped.madvise(mmap.MADV_RANDOM)
        self._codes = codes

    def _blocks(self) -> Iterator[tuple[int, np.ndarray]]:
        """Read a mapped file directly, which is far faster than page faults."""
        size, dimensions = self.documents.shape
        if not isinstance(self.documents, np.memmap) or self.documents.filename is None:
            for start in range(0, size, _BLOCK):
                yield start, self.documents[start : start + _BLOCK]
            return
        buffer = np.empty((_BLOCK, dimensions), self.documents.dtype)
        with open(self.documents.filename, "rb", buffering=0) as stream:
            stream.seek(self.documents.offset)
            for start in range(0, size, _BLOCK):
                block = buffer[: size - start]
                view = memoryview(block.data).cast("B")
                while view:
                    if not (count := stream.readinto(view)):
                        raise OSError("Truncated vectors")
                    view = view[count:]
                if hasattr(os, "posix_fadvise"):
                    # Do not push the rest of the index out of the page cache.
                    os.posix_fadvise(
                        stream.fileno(),
                        stream.tell() - block.nbytes,
                        block.nbytes,
                        os.POSIX_FADV_DONTNEED,
                    )
                yield start, block

    def _candidates(
        self,
        codes: np.ndarray,
        vector: np.ndarray,
        eligible: np.ndarray,
        least: float,
        k: int,
    ) -> np.ndarray:
        """Return every row that may belong to the k best."""
        # By Cauchy-Schwarz, no score differs from its estimate by more.
        norm = np.linalg.norm(vector)
        buffer = np.empty((_BLOCK, codes.shape[1]), np.float32)
        best = np.empty(0, np.float32)
        rows, limits = [np.empty(0, np.int64)], [best]
        # Small blocks stay in the CPU cache through all steps.
        for start in range(0, len(codes), _BLOCK):
            part = slice(start, start + _BLOCK)
            if not eligible[part].any():
                continue
            block = codes[part]
            values = buffer[: len(block)]
            np.copyto(values, block)
            estimates = np.einsum("ij,j->i", values, vector) * self._scale[part]
            margin = self._error[part] * norm + _ROUNDING
            keep = np.flatnonzero(eligible[part] & (estimates + margin >= least))
            if not len(keep):
                continue
            estimates, margin = estimates[keep], margin[keep]
            rows.append(keep + start)
            limits.append(estimates + margin)
            # Once k rows certainly reach a score, all others must be able to.
            best = np.concatenate([best, estimates - margin])
            if len(best) >= k:
                best = np.partition(best, len(best) - k)[len(best) - k :]
                least = max(least, float(best[0]))
        return np.concatenate(rows)[np.concatenate(limits) >= least]

    def nearest(
        self, vector: np.ndarray, eligible: np.ndarray, least: float, k: int
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """Return the same rows and scores as a full scan, or None without a copy."""
        self._ready.wait()
        if self._codes is None:
            return None
        rows = self._candidates(self._codes, vector, eligible, least, k)
        scores = np.einsum("ij,j->i", self.documents[rows], vector)
        return closest(scores, rows, least, k)
