"""Train local latent semantic indexing vectors and query them without pickles."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import numpy as np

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

    def similarities(self, query: str | int) -> np.ndarray | None:
        """Compute cosine similarity to a text query or indexed paper."""
        if self.documents is None:
            return None
        if isinstance(query, int):
            vector = self.documents[query]
        else:
            words = Counter(_WORD.findall(query.lower()))
            vector = np.zeros(self.documents.shape[1], dtype=np.float32)
            for word, count in words.items():
                if word in self.vocabulary:
                    vector += count * self.terms[self.vocabulary[word]]
            norm = np.linalg.norm(vector)
            if norm < 1e-6:
                return None
            vector /= norm
        # Avoid starting a BLAS thread pool for every incoming request.
        return np.einsum("ij,j->i", self.documents, vector)
