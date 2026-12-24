"""Build and query optional, local multilingual title embeddings.

Only the explicit --download command contacts the model repository. The web
server reads pinned local files and never sends titles or queries to a model API.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import Executor, ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
from typing import BinaryIO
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
MAX_WORKERS = 6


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


def encode_titles(
    encoder: Encoder, titles: list[str], pool: Executor | None = None
) -> np.ndarray:
    """Group similar lengths to reduce padding, then restore exact row order."""
    result = np.empty((len(titles), DIMENSIONS), np.float32)
    order = sorted(range(len(titles)), key=lambda i: len(titles[i]))
    # Workers share these batches, so their number cannot change a vector.
    batches = [order[start : start + 32] for start in range(0, len(titles), 32)]
    vectors = (pool.map if pool else map)(
        lambda rows: encoder.encode([titles[i] for i in rows]), batches
    )
    for rows, block in zip(batches, vectors, strict=True):
        result[rows] = block
    return result


def _blocks(db: sqlite3.Connection, start: int = 0) -> Iterator[list[str]]:
    rows = db.execute(
        "SELECT title FROM papers WHERE rowid >= ? ORDER BY rowid", (start,)
    )
    while block := rows.fetchmany(BLOCK):
        yield [row[0] for row in block]


def _cached_block(cache: Path, titles: list[str]) -> tuple[Path, np.ndarray | None]:
    """Find vectors for exactly these titles in an earlier build."""
    key = hashlib.sha256(json.dumps(titles, ensure_ascii=False).encode()).hexdigest()
    path = cache / f"{key}.npy"
    if not path.is_file():
        return path, None
    block = np.load(path, allow_pickle=False)
    if block.shape != (len(titles), DIMENSIONS) or not np.isfinite(block).all():
        raise ValueError(f"Invalid cached embeddings: {path}")
    return path, block


def _progress(done: int, size: int) -> None:
    sys.stdout.write(f"Encoded {done:,} of {size:,} titles\n")
    sys.stdout.flush()


def build_embeddings(
    directory: Path, encoder: Encoder, *, workers: int = 1, cache_blocks: bool = True
) -> None:
    """Resume after interruptions and publish only complete arrays.

    By default every block is also kept for later corpora, which doubles the
    disk space. Without `cache_blocks`, existing blocks are still read, but new
    vectors exist only in one array that grows in place.
    """
    cache = directory.parent / (VERSION + "-blocks")
    with (
        closing(
            sqlite3.connect((directory / "papers.db").as_uri() + "?mode=ro", uri=True)
        ) as db,
        ThreadPoolExecutor(workers) if workers > 1 else nullcontext() as pool,
    ):
        size = db.execute("SELECT count(*) FROM papers").fetchone()[0]
        if cache_blocks:
            _build_cached(directory, cache, db, size, encoder, pool)
        else:
            _build_in_place(directory, cache, db, size, encoder, pool)


def _build_cached(
    directory: Path,
    cache: Path,
    db: sqlite3.Connection,
    size: int,
    encoder: Encoder,
    pool: Executor | None,
) -> None:
    cache.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp) / ARRAY
        matrix = np.lib.format.open_memmap(
            staged, mode="w+", dtype=np.float32, shape=(size, DIMENSIONS)
        )
        start = 0
        for titles in _blocks(db):
            path, block = _cached_block(cache, titles)
            if block is None:
                block = encode_titles(encoder, titles, pool)
                partial = Path(temp) / "block.npy"
                np.save(partial, block, allow_pickle=False)
                partial.replace(path)
            matrix[start : start + len(titles)] = block
            start += len(titles)
            _progress(start, size)
        matrix.flush()
        del matrix
        staged.replace(directory / ARRAY)


def _resume(stream: BinaryIO, size: int) -> int:
    """Keep the leading intact blocks of a partial array and drop the rest."""
    buffer = io.BytesIO()
    np.lib.format.write_array_header_1_0(
        buffer,
        {
            "descr": np.lib.format.dtype_to_descr(np.dtype(np.float32)),
            "fortran_order": False,
            "shape": (size, DIMENSIONS),
        },
    )
    header = buffer.getvalue()
    stream.seek(0)
    if stream.read(len(header)) != header:
        stream.truncate(0)
        stream.write(header)
        return 0
    done = 0
    while done < size:
        rows = min(BLOCK, size - done)
        content = stream.read(rows * DIMENSIONS * 4)
        if len(content) != rows * DIMENSIONS * 4:
            break
        block = np.frombuffer(content, np.float32).reshape(rows, DIMENSIONS)
        # The comparison is also false for NaN, and lost writes leave zeros.
        if not (np.abs(np.linalg.norm(block, axis=1) - 1) < 1e-3).all():
            break
        done += rows
    stream.truncate(len(header) + done * DIMENSIONS * 4)
    return done


def _build_in_place(
    directory: Path,
    cache: Path,
    db: sqlite3.Connection,
    size: int,
    encoder: Encoder,
    pool: Executor | None,
) -> None:
    import fcntl  # Unix only. Searching must also work on Windows.

    target = directory / ARRAY
    try:
        _load_array(directory, size)
        return
    except (OSError, ValueError):
        pass  # Missing or incomplete, so build it.
    partial = directory / (ARRAY + ".partial")
    # Append mode always writes at the end, also after a truncation.
    with partial.open("a+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another process is building these embeddings") from exc
        done = _resume(stream, size)
        for titles in _blocks(db, done):
            _, block = _cached_block(cache, titles)
            if block is None:
                block = encode_titles(encoder, titles, pool)
            stream.write(block.astype(np.float32, copy=False).tobytes())
            stream.flush()
            done += len(titles)
            _progress(done, size)
        os.fsync(stream.fileno())
        partial.replace(target)


def _load_array(directory: Path, size: int) -> np.ndarray:
    documents = np.load(directory / ARRAY, mmap_mode="r", allow_pickle=False)
    if documents.shape != (size, DIMENSIONS) or documents.dtype != np.float32:
        raise ValueError("Incompatible multilingual index")
    return documents


class NeuralIndex:
    """Read an existing title matrix without allocating a dense copy."""

    def __init__(self, directory: Path, size: int) -> None:
        """Reject a matrix with mismatched rows before it can return wrong titles."""
        self.documents = _load_array(directory, size)
        self.encoder = Encoder()

    def vector(self, query: str) -> np.ndarray:
        """Embed one question."""
        return self.encoder.encode([query], query=True)[0]

    def similarities(self, query: str) -> np.ndarray:
        """Compute exact cosine scores without starting a BLAS thread pool."""
        return np.einsum("ij,j->i", self.documents, self.vector(query))


def main() -> None:
    """Build the optional multilingual index with explicit download consent."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--sample", action="store_true")
    parser.add_argument(
        "--download", action="store_true", help="Download missing verified model files"
    )
    parser.add_argument(
        "--threads",
        type=int,
        choices=range(1, 17),
        help="ONNX threads per batch, 4 by default or 1 with several workers",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        choices=range(1, MAX_WORKERS + 1),
        help="Batches encoded in parallel",
    )
    parser.add_argument(
        "--no-block-cache",
        action="store_true",
        help="Store new vectors once. Existing cached blocks are still used",
    )
    args = parser.parse_args()
    threads = args.threads or (4 if args.workers == 1 else 1)
    if args.workers > 1 and args.workers * threads > MAX_WORKERS:
        parser.error(f"--workers times --threads must not exceed {MAX_WORKERS}")
    path = args.data / "sample.jsonl" if args.sample else corpus(args.data)
    directory = build(path, generation(path))
    try:
        encoder = Encoder(download=args.download, threads=threads)
        build_embeddings(
            directory,
            encoder,
            workers=args.workers,
            cache_blocks=not args.no_block_cache,
        )
    except ImportError:
        parser.error(
            'Install the multilingual extra with pip install -e ".[multilingual]"'
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
