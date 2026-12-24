"""Check the language of every retrieval abstract with an independent detector, offline.

The builders select abstracts by label and word lists. This script asks CLD2 instead and
prints aggregate counts only. It changes no corpus and no rule. It needs two optional
packages, `pip install pycld2==0.42 duckdb`, and runs from `backend/`:

    python -m evals.corpus_languages --workers 4 > languages.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from importlib import import_module
from itertools import islice
from pathlib import Path
from typing import Any

from scripts import build_atlas as atlas
from scripts import extend_snapshot as snapshot
from scripts import ingest_openalex as api

QUALITY = Path(__file__).resolve().parents[2] / "docs/quality"
# Corpus file and its only language. The last file holds two, told apart by label.
CORPORA = (
    ("atlas.jsonl", "en"),
    ("atlas-de.jsonl", "de"),
    ("atlas-pt-es.jsonl", None),
)
LARGEST_BELOW, SECOND_FROM = 90, 10
UNKNOWN = "un"
BATCH = 256
NOTE = (
    "The detector is a second opinion, not the truth. Close languages, short texts and "
    "quoted titles can mislead it. No record was removed or kept because of it."
)


def _optional(name: str) -> Any:
    try:
        return import_module(name)
    except ImportError:
        raise ValueError(
            f"{name} is missing. Run pip install pycld2==0.42 duckdb"
        ) from None


def _report(folder: Path, file: str) -> dict[str, Any]:
    return json.loads((folder / f"rag-{Path(file).stem}.json").read_text("utf-8"))


def read(path: Path, report: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield all records, then fail unless the file is the one in its build report."""
    digest, count = hashlib.sha256(), 0
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            count += 1
            yield json.loads(line)
    if (digest.hexdigest(), count) != (report["sha256"], report["documents"]):
        raise ValueError(f"{path.name} does not match its build report")


def original_labels(
    ids: list[str], files: list[Path], expected: dict[str, int]
) -> dict[str, str]:
    """Look up the OpenAlex label of every ID and compare the counts with the build."""
    duckdb = _optional("duckdb")
    if len(set(ids)) != len(ids):
        raise ValueError("The corpus repeats an ID")
    with duckdb.connect(config={"threads": 4}) as db:
        rows = db.execute(
            "SELECT id, language FROM read_parquet($files) WHERE id IN"
            " (SELECT unnest($ids::VARCHAR[]))",
            {
                "files": [str(path) for path in files],
                "ids": [f"https://openalex.org/{key}" for key in ids],
            },
        ).fetchall()
    labels = {api.work_id(key): language for key, language in rows}
    # A second row for one ID could carry another label.
    if len(rows) != len(ids) or labels.keys() != set(ids):
        raise ValueError("Not every ID has exactly one row in the pinned files")
    if Counter(labels.values()) != Counter(expected):
        raise ValueError("The labels do not match the counts in the build report")
    return labels


def measure(batch: list[tuple[str, str]]) -> Counter[tuple[str, str, str]]:
    """Count detector results for pairs of expected language and text."""
    cld2 = _optional("pycld2")
    counts: Counter[tuple[str, str, str]] = Counter()
    for expected, text in batch:
        counts[expected, "documents", ""] += 1
        try:
            reliable, _, details = cld2.detect(text, isPlainText=True)
        except cld2.error:
            # The detector refuses some characters. Its message is not repeated.
            counts[expected, "failed", ""] += 1
            continue
        (_, largest, percent, _), (_, second, second_percent, _) = details[:2]
        counts[expected, "largest", largest] += 1
        findings = {
            "unexpected": largest != expected,
            "unreliable": not reliable,
            "largest_below_90_percent": percent < LARGEST_BELOW,
            "second_from_10_percent": second != UNKNOWN
            and second_percent >= SECOND_FROM,
        }
        if findings["second_from_10_percent"]:
            counts[expected, "second", second] += 1
        for name, found in findings.items():
            counts[expected, name, ""] += found
        counts[expected, "without_finding", ""] += not any(findings.values())
    return counts


def _count(
    texts: Iterable[tuple[str, str]], workers: int
) -> Counter[tuple[str, str, str]]:
    """Measure in batches, so that texts never pile up in memory."""
    texts = iter(texts)
    batches = iter(lambda: list(islice(texts, BATCH)), [])
    total: Counter[tuple[str, str, str]] = Counter()
    if workers == 1:
        for batch in batches:
            total.update(measure(batch))
        return total
    with ProcessPoolExecutor(max_workers=workers) as pool:
        while window := list(islice(batches, workers * 8)):
            for counts in pool.map(measure, window):
                total.update(counts)
    return total


def _summary(counts: Counter[tuple[str, str, str]], language: str) -> dict[str, Any]:
    single = (
        "documents",
        "without_finding",
        "unexpected",
        "unreliable",
        "largest_below_90_percent",
        "second_from_10_percent",
        "failed",
    )

    def by_language(kind: str) -> dict[str, int]:
        return {
            code: n
            for (expected, name, code), n in counts.items()
            if (expected, name) == (language, kind)
        }

    return {
        **{name: counts[language, name, ""] for name in single},
        "largest_language": by_language("largest"),
        "second_language": by_language("second"),
    }


def evaluate(
    data: Path, cache: Path, pins: Path, quality: Path, workers: int = 1
) -> dict[str, Any]:
    """Verify all inputs against the build reports and measure every abstract once."""
    cld2, duckdb = _optional("pycld2"), _optional("duckdb")
    shards = atlas.load_pins(pins)
    hashes = {shard.name: shard.sha256 for shard in shards}
    reports = {file: _report(quality, file) for file, _ in CORPORA}
    if any(report["inputs"]["shards"] != hashes for report in reports.values()):
        raise ValueError("The corpora were built from different pinned files")
    mixed = CORPORA[-1][0]
    ids = [item["id"] for item in read(data / "rag" / mixed, reports[mixed])]
    files = [path for _, path in atlas._prepare(cache, shards, False)]
    expected = {
        code: part["documents"] for code, part in reports[mixed]["languages"].items()
    }
    labels = original_labels(ids, files, expected)
    counts: Counter[tuple[str, str, str]] = Counter()
    for file, language in CORPORA:
        documents = read(data / "rag" / file, reports[file])
        counts += _count(
            ((language or labels[item["id"]], item["text"]) for item in documents),
            workers,
        )
    languages = [language for _, language in CORPORA if language] + sorted(expected)
    return {
        "schema_version": 1,
        "note": NOTE,
        "versions": {
            "pycld2": cld2.__version__,
            "cld2": cld2.VERSION,
            "duckdb": duckdb.__version__,
        },
        "detector_options": {"isPlainText": True},
        "snapshot": {"revision": snapshot.REVISION, "files": len(shards)},
        "corpora": {
            file: {name: report[name] for name in ("sha256", "documents")}
            for file, report in reports.items()
        },
        "documents": sum(report["documents"] for report in reports.values()),
        "languages": {language: _summary(counts, language) for language in languages},
    }


def main() -> None:
    """Print the aggregate report as JSON."""
    parser = argparse.ArgumentParser(
        description=__doc__.partition("\n")[0], epilog=NOTE
    )
    parser.add_argument("--data-dir", type=Path, default=api.DATA)
    parser.add_argument("--cache-dir", type=Path, default=snapshot.CACHE)
    parser.add_argument("--pins", type=Path, default=atlas.PINS)
    parser.add_argument(
        "--reports", type=Path, default=QUALITY, help="Folder with the build reports"
    )
    parser.add_argument("--workers", type=int, default=1, help="Detector processes")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    try:
        result = evaluate(
            args.data_dir, args.cache_dir, args.pins, args.reports, args.workers
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
