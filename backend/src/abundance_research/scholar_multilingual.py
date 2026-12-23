"""Build and query optional, local multilingual title embeddings.

Only the explicit --download command contacts the model repository. The web
server reads pinned local files and never sends titles or queries to a model API.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen

import numpy as np

from .scholar_index import build, corpus, generation

REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
REPOSITORY = (
    f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{REVISION}/onnx"
)
MODEL = "model_qint8_avx512_vnni.onnx"
FILES = {
    MODEL: "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}
DIMENSIONS = 384
MAX_TOKENS = 80
# The filename versions the complete representation, including tokenization.
VERSION = f"e5-{REVISION[:10]}-title-{MAX_TOKENS}-v1"
ARRAY = VERSION + ".npy"
BLOCK = 4096


def model_directory() -> Path:
    """Locate the private directory shared by the indexer and HTTP service."""
    return Path(
        os.getenv("SCHOLAR_E5_DIR", Path.home() / ".cache/abundance/models/e5-small")
    )


def digest(path: Path) -> str:
    """Hash a local artifact in bounded memory."""
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def verify_files(directory: Path, *, download: bool = False) -> None:
    """Validate tokenizer and weights before loading either artifact."""
    verify_artifacts(directory, REPOSITORY, FILES, download=download)


def verify_artifacts(
    directory: Path, repository: str, files: dict[str, str], *, download: bool = False
) -> None:
    """Verify a pinned model bundle, publishing missing artifacts only on opt-in."""
    for name, expected in files.items():
        path = directory / name
        if not path.is_file() and download:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                staged = Path(temp, path.name)
                with (
                    urlopen(f"{repository}/{name}", timeout=90) as response,
                    staged.open("wb") as out,
                ):
                    shutil.copyfileobj(response, out)
                if digest(staged) != expected:
                    raise ValueError(f"Checksum mismatch for {name}")
                staged.replace(path)
        elif not path.is_file() or digest(path) != expected:
            raise ValueError(f"Missing or invalid model file: {path}")


def pool(states: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Mean-pool non-padding tokens and normalize once for cosine search."""
    vectors = np.einsum("btd,bt->bd", states, mask.astype(np.float32))
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or (norms == 0).any():
        raise ValueError("Invalid E5 embedding")
    return vectors / norms


class Encoder:
    """Encode short text using a pinned quantized E5 model on CPU."""

    def __init__(self, *, download: bool = False, threads: int = 1) -> None:
        """Load optional dependencies only for an explicitly built neural index."""
        ort = importlib.import_module("onnxruntime")
        tokenizer = importlib.import_module("tokenizers")
        directory = model_directory()
        verify_files(directory, download=download)
        self.tokenizer = tokenizer.Tokenizer.from_file(
            str(directory / "tokenizer.json")
        )
        self.tokenizer.enable_padding(pad_token="<pad>", pad_id=1)
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(
            str(directory / MODEL), options, providers=["CPUExecutionProvider"]
        )

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Use asymmetric prefixes for multilingual query-to-title retrieval."""
        prefix = "query: " if query else "passage: "
        encoded = self.tokenizer.encode_batch([prefix + text for text in texts])
        mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
        feed = {
            "input_ids": np.array([item.ids for item in encoded], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.zeros_like(mask),
        }
        return pool(self.session.run(["last_hidden_state"], feed)[0], mask)


def encode_titles(encoder: Encoder, titles: list[str]) -> np.ndarray:
    """Group similar lengths to reduce padding, then restore exact row order."""
    result = np.empty((len(titles), DIMENSIONS), np.float32)
    order = sorted(range(len(titles)), key=lambda i: len(titles[i]))
    for start in range(0, len(titles), 32):
        rows = order[start : start + 32]
        result[rows] = encoder.encode([titles[i] for i in rows])
    return result


def _blocks(db: sqlite3.Connection) -> Iterator[list[str]]:
    rows = db.execute("SELECT title FROM papers ORDER BY rowid")
    while block := rows.fetchmany(BLOCK):
        yield [row[0] for row in block]


def build_embeddings(directory: Path, encoder: Encoder) -> None:
    """Reuse completed blocks after interruptions and publish only complete arrays."""
    target = directory / ARRAY
    cache = directory.parent / (VERSION + "-blocks")
    cache.mkdir(mode=0o700, exist_ok=True)
    with closing(
        sqlite3.connect((directory / "papers.db").as_uri() + "?mode=ro", uri=True)
    ) as db:
        size = db.execute("SELECT count(*) FROM papers").fetchone()[0]
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            staged = Path(temp) / ARRAY
            matrix = np.lib.format.open_memmap(
                staged, mode="w+", dtype=np.float32, shape=(size, DIMENSIONS)
            )
            start = 0
            for titles in _blocks(db):
                key = hashlib.sha256(
                    json.dumps(titles, ensure_ascii=False).encode()
                ).hexdigest()
                path = cache / f"{key}.npy"
                if not path.is_file():
                    vectors = encode_titles(encoder, titles)
                    partial = Path(temp) / "block.npy"
                    np.save(partial, vectors, allow_pickle=False)
                    partial.replace(path)
                block = np.load(path, allow_pickle=False)
                if (
                    block.shape != (len(titles), DIMENSIONS)
                    or not np.isfinite(block).all()
                ):
                    raise ValueError(f"Invalid cached embeddings: {path}")
                matrix[start : start + len(titles)] = block
                start += len(titles)
                sys.stdout.write(f"Encoded {start:,} of {size:,} titles\n")
                sys.stdout.flush()
            matrix.flush()
            del matrix
            staged.replace(target)


class NeuralIndex:
    """Read an existing title matrix without allocating a dense copy."""

    def __init__(self, directory: Path, size: int) -> None:
        """Reject a matrix with mismatched rows before it can return wrong titles."""
        self.documents = np.load(directory / ARRAY, mmap_mode="r", allow_pickle=False)
        if (
            self.documents.shape != (size, DIMENSIONS)
            or self.documents.dtype != np.float32
        ):
            raise ValueError("Incompatible multilingual index")
        self.encoder = Encoder()

    def similarities(self, query: str) -> np.ndarray:
        """Compute exact cosine scores without starting a BLAS thread pool."""
        vector = self.encoder.encode([query], query=True)[0]
        return np.einsum("ij,j->i", self.documents, vector)


def main() -> None:
    """Build the optional multilingual index with explicit download consent."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--sample", action="store_true")
    parser.add_argument(
        "--download", action="store_true", help="Download missing verified model files"
    )
    parser.add_argument("--threads", type=int, default=4, choices=range(1, 17))
    args = parser.parse_args()
    path = args.data / "sample.jsonl" if args.sample else corpus(args.data)
    directory = build(path, generation(path))
    try:
        encoder = Encoder(download=args.download, threads=args.threads)
        build_embeddings(directory, encoder)
    except ImportError:
        parser.error(
            'Install the multilingual extra with pip install -e ".[multilingual]"'
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
