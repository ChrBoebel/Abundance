"""Reuse a finished lexical index from a private directory, if one is configured."""

from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

logger = logging.getLogger(__name__)

_CACHE_KIB = 64 * 1024


def index_directory() -> Path | None:
    """Return the configured directory. Without one, nothing is written."""
    value = os.getenv("RAG_INDEX_DIR", "").strip()
    return Path(value) if value else None


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _require_private(directory: Path) -> None:
    """Refuse a directory in which other users could place an index."""
    info = directory.stat()
    if hasattr(os, "getuid") and (info.st_uid != os.getuid() or info.st_mode & 0o022):
        raise PermissionError("Index directory is not private")


def _open(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    db = sqlite3.connect(uri, uri=True, check_same_thread=False)
    db.execute(f"PRAGMA cache_size=-{_CACHE_KIB}")
    return db


def _publish(directory: Path, key: str, fill: Callable[[sqlite3.Connection], None]) -> Path:
    """Build beside the target and expose only a complete read-only file."""
    with tempfile.TemporaryDirectory(dir=directory, prefix=".build-") as temporary:
        staged = Path(temporary) / "index"
        db = sqlite3.connect(staged)
        try:
            # An interrupted build is discarded, so it needs no journal.
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            fill(db)
            db.commit()
        finally:
            db.close()
        with staged.open("rb+") as stream:
            os.fsync(stream.fileno())
        # The name carries the checksum, so one rename publishes both.
        target = directory / f"{key}-{_digest(staged)}.sqlite"
        staged.chmod(0o400)
        staged.replace(target)
    return target


def open_prepared(directory: Path, key: str) -> sqlite3.Connection:
    """Return a verified stored index without writing anything.

    Raise OSError if the directory has no complete index for this key.
    """
    _require_private(directory)
    for path in sorted(directory.glob(f"{key}-*.sqlite")):
        if path.stem == f"{key}-{_digest(path)}":
            return _open(path)
    raise FileNotFoundError("No prepared lexical index")


def open_index(
    directory: Path, key: str, fill: Callable[[sqlite3.Connection], None]
) -> sqlite3.Connection | None:
    """Return a verified read-only index, or None if the directory is unusable.

    `fill` writes a new index. Its own ValueError passes through unchanged and
    leaves nothing behind.
    """
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        _require_private(directory)
        damaged = []
        for path in sorted(directory.glob(f"{key}-*.sqlite")):
            if path.stem == f"{key}-{_digest(path)}":
                return _open(path)
            damaged.append(path)
        if damaged:
            logger.warning("Rebuilding a damaged lexical index")
        target = _publish(directory, key, fill)
        for path in damaged:
            if path != target:
                path.unlink(missing_ok=True)
        return _open(target)
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Persistent lexical index disabled: %s", type(exc).__name__)
        return None
