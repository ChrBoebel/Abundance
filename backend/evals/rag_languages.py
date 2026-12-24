"""Check per language whether a title leads back to its own abstract in the full corpus.

Fixed before any measurement: the combined corpus, the 50 works with the smallest SHA-256
of their ID for each language of the abstract, and the complete title as the only query.
Every query runs once with word search alone and once combined with the local E5 vectors.

Read the counts with these limits:

- The language is that of the abstract, as labeled by OpenAlex. The language of the title
  is not known. A Portuguese abstract can have an English title, for example.
- Finding one known work is not relevance in general, and nothing here measures
  translation or questions asked in another language.
- The index knows the titles. Their words are no evidence for a hit, but a passage that
  lacks them loses nothing. Real questions do not have this advantage.
- The languages differ greatly in size, so there is no overall figure.
- Damaged texts named by a fixed list are never found. If the list applies,
  `excluded_targets` counts them, and they remain among the queries.

The output holds counts, versions and checksums, never titles, texts, IDs or paths. The
run stops if a file or the vectors are missing or if the search falls back to words. It
needs the optional package `duckdb` and runs from `backend/`:

    python -m evals.rag_languages > languages.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Sequence
from hashlib import sha256
from heapq import nsmallest
from pathlib import Path
from typing import Any

from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.application.errors import ResearchFailure
from evals import corpus_languages as origin
from evals.rag_retrieval import (
    LIMIT,
    Case,
    MissingVectorsError,
    excluded_targets,
    measure,
)

COMBINED = "atlas-en-de-pt-es.jsonl"
PER_LANGUAGE = 50
PROTOCOL = "title-to-abstract-by-language-v1"


def check_parts(parts: Iterable[Path], combined: str) -> None:
    """Require that the combined file is exactly the given files in this order."""
    digest = sha256()
    for path in parts:
        with path.open("rb") as source:
            while chunk := source.read(1 << 20):
                digest.update(chunk)
    if digest.hexdigest() != combined:
        raise ValueError("The combined corpus is not the three verified files in order")


def select(language: str, works: Iterable[tuple[str, str]]) -> list[Case]:
    """Take the titles of the works with the smallest SHA-256 of their ID."""
    keyed = ((sha256(key.encode()).hexdigest(), key, title) for key, title in works)
    chosen = nsmallest(PER_LANGUAGE, keyed)
    if len(chosen) < PER_LANGUAGE:
        raise ValueError(f"Fewer than {PER_LANGUAGE} works for {language}")
    return [(language, key, title) for _, key, title in chosen]


def load_cases(
    data: Path, cache: Path, pins: Path, reports: dict[str, dict[str, Any]]
) -> list[Case]:
    """Choose the queries from the verified single files and the original labels."""
    shards = origin.atlas.load_pins(pins)
    hashes = {shard.name: shard.sha256 for shard in shards}
    if any(report["inputs"]["shards"] != hashes for report in reports.values()):
        raise ValueError("The corpora were built from different pinned files")
    cases: list[Case] = []
    for file, language in origin.CORPORA:
        rows = origin.read(data / "rag" / file, reports[file])
        works = ((row["id"], row["title"]) for row in rows)
        if language:
            cases += select(language, works)
            continue
        mixed = list(works)
        expected = {
            code: part["documents"] for code, part in reports[file]["languages"].items()
        }
        files = [path for _, path in origin.atlas._prepare(cache, shards, False)]
        labels = origin.original_labels([key for key, _ in mixed], files, expected)
        for code in sorted(expected):
            cases += select(code, (work for work in mixed if labels[work[0]] == code))
    return cases


def compare(
    source: LocalCorpusEvidenceSource, cases: Sequence[Case]
) -> dict[str, dict[str, Any]]:
    """Run the same titles through one index without and with its vectors."""
    vectors = source._vectors
    if vectors is None:
        raise MissingVectorsError("No usable vectors for the combined corpus")
    try:
        source._vectors = None
        lexical = measure(source, cases)
        source._vectors = vectors
        combined = measure(source, cases)
        # The adapter drops its vectors when a query cannot be encoded.
        if source._vectors is None:
            raise MissingVectorsError("Encoding failed, the search fell back to words")
    finally:
        source._vectors = vectors
    return {
        language: {
            "queries": sum(case[0] == language for case in cases),
            "lexical": lexical[language],
            "combined": combined[language],
            **excluded_targets(source, (case for case in cases if case[0] == language)),
        }
        for language in dict.fromkeys(case[0] for case in cases)
    }


def evaluate(data: Path, cache: Path, pins: Path, quality: Path) -> dict[str, Any]:
    """Verify the corpus and its parts, then measure every language on its own."""
    reports = {file: origin._report(quality, file) for file, _ in origin.CORPORA}
    source = LocalCorpusEvidenceSource(data / "rag" / COMBINED)
    check_parts((data / "rag" / file for file in reports), source._digest)
    # Missing vectors should stop the run before the pinned files are verified.
    if source.vector_version() is None:
        raise MissingVectorsError("No usable vectors for the combined corpus")
    results = compare(source, load_cases(data, cache, pins, reports))
    return {
        "protocol": PROTOCOL,
        "per_language": PER_LANGUAGE,
        "limit": LIMIT,
        "versions": {
            item.name: item.version for item in source.observability_artifacts("")
        },
        "combined_sha256": source._digest,
        "corpora": {
            file: {name: report[name] for name in ("sha256", "documents")}
            for file, report in reports.items()
        },
        "languages": results,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Print the counts of each language as JSON."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--data-dir", type=Path, default=origin.api.DATA)
    parser.add_argument("--cache-dir", type=Path, default=origin.snapshot.CACHE)
    parser.add_argument("--pins", type=Path, default=origin.atlas.PINS)
    parser.add_argument(
        "--reports",
        type=Path,
        default=origin.QUALITY,
        help="Folder with the build reports",
    )
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.data_dir, args.cache_dir, args.pins, args.reports)
    except ResearchFailure:
        sys.stderr.write("The combined corpus is missing or invalid.\n")
        return 1
    except OSError as exc:
        # The full message would repeat a private path.
        sys.stderr.write(f"{exc.strerror or 'A pinned input file is missing.'}\n")
        return 1
    except (MissingVectorsError, ValueError, KeyError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
