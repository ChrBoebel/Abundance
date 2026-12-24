"""Check offline that the private DeepSearch has its prepared indexes, then serve it.

Without `--serve`, the command only opens the files that the settings in the process
environment name. With `--serve`, it passes the opened indexes to the normal server, which
starts only if all of them are ready. Neither builds, downloads or contacts a provider.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from abundance_research.adapters.index_cache import index_directory
from abundance_research.adapters.local_corpus import CorpusStatus, PassagesAgent
from abundance_research.adapters.verification import PROMPT_VERSION
from abundance_research.application.errors import ResearchFailure
from abundance_research.application.graph import RESEARCH_GRAPH_VERSION
from abundance_research.bootstrap import build_passages, build_research_engine
from abundance_research.scholar import ScholarCatalog
from abundance_research.settings import AbundanceSettings

BACKEND = Path(__file__).resolve().parents[1]
REQUIRED = {
    "retrieval_mode": "hybrid",
    "claim_verification_mode": "on",
    "rag_embeddings": "openrouter",
}
# The check alone reads only these. No secret ever reaches the validation.
_SETTINGS = {
    f"ABUNDANCE_{name.upper()}" for name in (*REQUIRED, "rag_corpus", "max_evidence_excerpt_chars")
}


class NotReady(Exception):
    """A missing part. The message contains no path and no setting value."""


def _say(text: str) -> None:
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


def read_settings() -> AbundanceSettings | None:
    """Return the settings that decide about indexes, or None after naming invalid ones."""
    try:
        return AbundanceSettings.from_environment(
            {name: value for name, value in os.environ.items() if name in _SETTINGS}
        )
    except ValidationError as exc:
        # Take only the names. The rest of the error repeats the rejected value.
        names = sorted({str(error["loc"][0]).upper() for error in exc.errors() if error["loc"]})
    for name in names:
        _say(f"NOT READY  settings: ABUNDANCE_{name} is invalid")
    return None


def _suitable(settings: AbundanceSettings) -> bool:
    problems = [
        f"ABUNDANCE_{name.upper()} must be {value}"
        for name, value in REQUIRED.items()
        if getattr(settings, name) != value
    ]
    if settings.rag_corpus is None:
        problems.append("ABUNDANCE_RAG_CORPUS is not set")
    directory = index_directory()
    if directory is None or not directory.is_dir():
        problems.append("RAG_INDEX_DIR names no existing directory")
    for problem in problems:
        _say(f"NOT READY  settings: {problem}")
    return not problems


def _corpus(status: CorpusStatus | None) -> CorpusStatus:
    if status is None:
        raise NotReady("the corpus or its stored word index is missing or invalid")
    if status.vectors is None:
        raise NotReady("the vectors or the local model are missing or invalid")
    return status


def _notes(status: CorpusStatus | None) -> str:
    notes = _corpus(status)
    return f"{notes.documents:,} notes with {notes.vectors}"


def _abstracts(status: CorpusStatus | None, expected: int) -> str:
    found = _corpus(status)
    if found.documents != expected:
        raise NotReady(f"{found.documents:,} abstracts instead of {expected:,}")
    if found.exclusions is None:
        raise NotReady("this file was never scanned for damaged texts")
    return (
        f"{found.documents:,} abstracts with {found.vectors}, text exclusions {found.exclusions}"
    )


def _titles(catalog: ScholarCatalog, expected: int) -> str:
    try:
        index = catalog.current()
    except Exception as exc:
        raise NotReady("the catalog or its title index is missing or incomplete") from exc
    size = len(index.meta)
    if size != expected:
        raise NotReady(f"{size:,} works instead of {expected:,}")
    if index.vectors.documents is None or len(index.vectors.documents) != size:
        raise NotReady("the SVD vectors are missing or incomplete")
    if index.neural is None:
        raise NotReady("the E5 title vectors or the local model are missing or invalid")
    return f"{size:,} works with SVD and E5"


def open_all(catalog: ScholarCatalog, passages: PassagesAgent, titles: int, abstracts: int) -> bool:
    """Open every index as the first search would, and name each part that is not ready."""
    _say("Opening the prepared indexes. Uncached files can take minutes.")
    started = time.monotonic()
    # The bundled notes come first, then the configured corpus.
    notes, *others = passages.status()
    ready = True
    for name, describe in (
        ("notes", lambda: _notes(notes)),
        ("abstracts", lambda: _abstracts(others[0] if others else None, abstracts)),
        ("titles", lambda: _titles(catalog, titles)),
    ):
        try:
            _say(f"ok         {name}: {describe()}")
        except NotReady as exc:
            ready = False
            _say(f"NOT READY  {name}: {exc}")
    versions = f"{RESEARCH_GRAPH_VERSION}, {PROMPT_VERSION}"
    _say(f"{'READY' if ready else 'NOT READY'}  {versions} [{time.monotonic() - started:.1f} s]")
    return ready


def check(titles: int, abstracts: int) -> bool:
    """Open the indexes in this process only."""
    settings = read_settings()
    if settings is None or not _suitable(settings):
        return False
    # The encoder for questions needs some key to exist. Nothing here sends a question.
    passages = build_passages(
        settings, {"OPENROUTER_API_KEY": "unused-offline-check"}, prepared_only=True
    )
    catalog = ScholarCatalog(BACKEND / "data", prepared_only=True)
    return open_all(catalog, passages, titles, abstracts)


def serve(titles: int, abstracts: int) -> bool:
    """Pass the opened indexes to the normal server. Without all of them, no port opens."""
    # The server reads its own configuration on import, as with every start.
    import backend_server

    settings = backend_server.load_settings()
    if not _suitable(settings):
        return False
    catalog = ScholarCatalog(BACKEND / "data", prepared_only=True)
    try:
        passages = build_passages(settings, os.environ, prepared_only=True)
        # The server builds its own engine. Notice a missing key before the long wait.
        build_research_engine(settings=settings, catalog=catalog, passages=passages)
    except ResearchFailure:
        _say("NOT READY  settings: a provider key or the bundled notes are missing")
        return False
    if not open_all(catalog, passages, titles, abstracts):
        return False
    # The title search loads its memory in the background. Users should not wait for it.
    catalog.current().warmed.wait()
    backend_server.serve(
        backend_server.create_app(settings=settings, catalog=catalog, passages=passages)
    )
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 only if everything expected is ready."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--titles", type=int, required=True, help="Expected works in the catalog")
    parser.add_argument("--abstracts", type=int, required=True, help="Expected local abstracts")
    parser.add_argument(
        "--serve", action="store_true", help="Start the private API with the opened indexes"
    )
    args = parser.parse_args(argv)
    if not args.serve:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")
    return 0 if (serve if args.serve else check)(args.titles, args.abstracts) else 1


if __name__ == "__main__":
    raise SystemExit(main())
