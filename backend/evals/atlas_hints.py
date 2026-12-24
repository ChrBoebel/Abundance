"""Replay the 780 recorded title hints on the larger atlas and compare the ranks.

The queries and targets stay those of `title_hints.csv`. Nothing is drawn again.
The script needs the atlas export, its manifest and a finished index. It writes
no files and prints only aggregates.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sqlite3
import statistics
import sys
import time
from collections.abc import Callable
from contextlib import closing
from copy import copy
from dataclasses import dataclass
from heapq import nsmallest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np

from abundance_research import scholar, scholar_vectors
from abundance_research import scholar_eval_full as evaluator
from abundance_research.scholar import Scholar
from abundance_research.scholar_index import find_prepared, generation, tokens
from abundance_research.scholar_vectors import Vectors
from evals import title_hints

BASE_SIZE = 603_095
RECORDING_SHA256 = "e863f1f9b65ffd1a82a5299c954b52079b53683fc52b79e33364b0aef387ea6c"
METHODS = title_hints.METHODS
# Visit all fields early, so that the first queries predict the total time.
STRIDE = 39
Results = dict[str, list[evaluator.Result]]


class _NoNeighbors(Vectors):
    """Match the evaluator's control without scanning a matrix to discard it."""

    def similarities(self, query: str | int) -> np.ndarray | None:
        if self.documents is None or self.vector(query) is None:
            return None
        return np.zeros(len(self.documents), np.float32)


@dataclass(frozen=True)
class Catalog:
    """Identify one export, its index and the part shared with the base."""

    index: Scholar
    directory: Path
    works: int
    sha256: str


def load_recording(content: bytes) -> tuple[list[evaluator.Query], Results]:
    """Read the frozen cases and ranks after checking them against the protocol."""
    if hashlib.sha256(content).hexdigest() != RECORDING_SHA256:
        raise ValueError("The recorded title hints have changed")
    text = content.decode("utf-8")
    title_hints.replay(text)
    cases: list[evaluator.Query] = []
    results: Results = {name: [] for name in METHODS}
    for row in csv.DictReader(io.StringIO(text)):
        words = evaluator._words(row["title"])
        kept = nsmallest(
            3, words, key=lambda word: evaluator._digest(f"{row['target']}:{word}")
        )
        if row["query"] != " ".join(word for word in words if word in kept):
            raise ValueError("A recorded query does not follow from its title")
        cases.append(
            evaluator.Query(
                row["target"], row["title"], row["field"], row["period"], row["query"]
            )
        )
        for name in METHODS:
            results[name].append(title_hints._result(row, name))
    return cases, results


def fingerprint(path: Path, prefix: int) -> tuple[int, str, str]:
    """Count works and hash the file as well as its first `prefix` lines."""
    digest = hashlib.sha256()
    works, start = 0, ""
    with path.open("rb") as stream:
        for line in stream:
            digest.update(line)
            works += 1
            if works == prefix:
                start = digest.hexdigest()
    return works, digest.hexdigest(), start


def ranker_sha256() -> str:
    """Identify the code that ranks the results."""
    digest = hashlib.sha256()
    for module in (scholar, scholar_vectors):
        digest.update(Path(str(module.__file__)).read_bytes())
    return digest.hexdigest()


def check_unchanged(ranker: str, versions: dict[Path, str]) -> None:
    """Discard a run if its code or one of its exports changed in the meantime."""
    if ranker_sha256() != ranker:
        raise ValueError("The ranking code changed during the run. Start it again")
    for path, version in versions.items():
        if generation(path) != version:
            raise ValueError(f"{path.name} was replaced during the run. Start it again")


def open_catalog(path: Path) -> Catalog:
    """Open the finished index of an export that starts with the base records."""
    version = generation(path)
    try:
        directory = find_prepared(version)
    except OSError as error:
        raise ValueError(f"{path.name}: {error}. Nothing was built") from error
    works, digest, start = fingerprint(path, BASE_SIZE)
    if start != title_hints.METADATA["sha256"]:
        raise ValueError(f"{path.name} does not start with the recorded base export")
    if generation(path) != version:
        raise ValueError(f"{path.name} was replaced while reading")
    # The multilingual index is irrelevant here and would use gigabytes.
    with patch.object(scholar, "ARRAY", "not-used.npy"):
        index = Scholar(directory)
    if len(index.meta) != works:
        raise ValueError(f"The index and {path.name} have different sizes")
    vectors = index.vectors
    if (
        vectors.documents is None
        or len(vectors.documents) != works
        or len(vectors.terms) != len(vectors.vocabulary)
    ):
        raise ValueError(f"The vectors of {path.name} are missing or incomplete")
    return Catalog(index, directory, works, digest)


def check_manifest(path: Path, catalog: Catalog) -> None:
    """Require the manifest that the builder published with the export."""
    manifest = json.loads(path.with_suffix(".manifest.json").read_text("utf-8"))
    recorded = manifest["file"], manifest["sha256"], manifest["totals"]["works"]
    if recorded != (path.name, catalog.sha256, catalog.works):
        raise ValueError(f"The manifest does not describe {path.name}")


def check_targets(index: Scholar, cases: list[evaluator.Query]) -> None:
    """Require every target under its ID with unchanged title, field and period."""
    problems = dict.fromkeys(("missing", "title", "field", "period"), 0)
    with closing(index.connect()) as db:
        for case in cases:
            row = db.execute(
                "SELECT title, field, year FROM papers WHERE id=?", (case.target,)
            ).fetchone()
            if row is None:
                problems["missing"] += 1
                continue
            first, last = map(int, case.period.split("-"))
            problems["title"] += row[0] != case.title
            problems["field"] += row[1] != case.field
            problems["period"] += not first <= row[2] <= last
    if any(problems.values()):
        raise ValueError(f"Targets differ from the recording: {problems}")


def run(
    catalog: Catalog,
    cases: list[evaluator.Query],
    log: Callable[[str], None] = lambda _: None,
) -> tuple[Results, dict[str, Any]]:
    """Search the whole catalog with every method, as the original evaluator does."""
    catalog.index.warmed.wait()
    control = copy(catalog.index)
    control.vectors = _NoNeighbors(catalog.directory)
    searches: dict[str, tuple[Scholar, scholar.Method]] = {
        "lexical": (catalog.index, "lexical"),
        "no_neighbors": (control, "hybrid"),
        "hybrid": (catalog.index, "hybrid"),
    }
    found: dict[str, dict[int, evaluator.Result]] = {name: {} for name in METHODS}
    times: dict[str, list[float]] = {name: [] for name in METHODS}
    order = [i for s in range(STRIDE) for i in range(s, len(cases), STRIDE)]
    for done, i in enumerate(order, 1):
        for name, (index, method) in searches.items():
            start = time.perf_counter()
            found[name][i] = evaluator.retrieve(index, cases[i], method)
            times[name].append(time.perf_counter() - start)
        if done in (len(order) // STRIDE, len(order) // 2):
            spent = sum(map(sum, times.values()))
            rest = spent / done * (len(order) - done) / 60
            log(f"{done} of {len(order)} queries, about {rest:.1f} minutes left")
    results = {
        name: [ranked[i] for i in range(len(cases))] for name, ranked in found.items()
    }
    timing = {
        name: {
            "median_ms": round(statistics.median(values) * 1000),
            "max_ms": round(max(values) * 1000),
        }
        for name, values in times.items()
    }
    return results, {"total_s": round(sum(map(sum, times.values())), 1), **timing}


def _scores(results: list[evaluator.Result]) -> dict[str, Any]:
    ranks = [result.rank for result in results]
    return {
        "first": ranks.count(1),
        "top_ten": len(ranks) - ranks.count(None),
        "Hit@1": ranks.count(1) / len(ranks),
        "Hit@10": 1 - ranks.count(None) / len(ranks),
        f"MRR@{evaluator.K}": statistics.mean(r.reciprocal for r in results),
    }


def compare(
    before: list[evaluator.Result], after: list[evaluator.Result]
) -> dict[str, Any]:
    """Count changes per query. Targets outside the top ten tie for last."""
    pairs = list(zip(before, after, strict=True))
    deltas = [new.reciprocal - old.reciprocal for old, new in pairs]
    return {
        "queries": len(pairs),
        "base": _scores(before),
        "atlas": _scores(after),
        "gains": sum(delta > 0 for delta in deltas),
        "losses": sum(delta < 0 for delta in deltas),
        "ties": deltas.count(0),
        "ties_outside_top_ten": sum(
            old.rank is None and new.rank is None for old, new in pairs
        ),
        "became_first": sum(old.rank != 1 and new.rank == 1 for old, new in pairs),
        "no_longer_first": sum(old.rank == 1 and new.rank != 1 for old, new in pairs),
        "entered_top_ten": sum(
            old.rank is None and new.rank is not None for old, new in pairs
        ),
        "left_top_ten": sum(
            old.rank is not None and new.rank is None for old, new in pairs
        ),
        f"MRR@{evaluator.K}_change": statistics.mean(deltas),
    }


def displaced(
    index: Scholar,
    cases: list[evaluator.Query],
    before: list[evaluator.Result],
    after: list[evaluator.Result],
) -> dict[str, int]:
    """Explain lost first places by the work that is now in front."""
    counts = dict.fromkeys(("added_work", "base_work", "no_result", "same_title"), 0)
    with closing(index.connect()) as db:
        for case, old, new in zip(cases, before, after, strict=True):
            if old.rank != 1 or new.rank == 1:
                continue
            if new.first_id is None:
                counts["no_result"] += 1
                continue
            (row,) = db.execute(
                "SELECT rowid FROM papers WHERE id=?", (new.first_id,)
            ).fetchone()
            # Base records come first in the export, in unchanged order.
            added = row >= BASE_SIZE
            counts["added_work" if added else "base_work"] += 1
            counts["same_title"] += tokens(new.first_title or "") == tokens(case.title)
    return counts


def report(
    catalog: Catalog, cases: list[evaluator.Query], before: Results, after: Results
) -> dict[str, Any]:
    """Compare both catalogs per method, field and period, then the methods."""

    def groups(attribute: str) -> dict[str, Any]:
        return {
            value: {
                name: compare(
                    *(
                        [r for r, c in zip(rows, cases) if getattr(c, attribute) == value]
                        for rows in (before[name], after[name])
                    )
                )
                for name in METHODS
            }
            for value in sorted({getattr(case, attribute) for case in cases})
        }

    methods = {}
    for name in METHODS:
        pairs = list(map(evaluator.Pair, cases, before[name], after[name]))
        methods[name] = {
            **compare(before[name], after[name]),
            f"MRR@{evaluator.K}_change_95pct": evaluator.interval(pairs),
            "lost_first_place_to": displaced(
                catalog.index, cases, before[name], after[name]
            ),
        }
    ranking = {}
    for name in title_hints.BASELINES:
        pairs = list(map(evaluator.Pair, cases, after[name], after["hybrid"]))
        ranking[name] = {
            **evaluator.summary(pairs, name),
            f"hybrid_minus_{name}_MRR@{evaluator.K}_95pct": evaluator.interval(pairs),
        }
    return {
        "base_to_atlas": methods,
        "methods_on_atlas": ranking,
        "fields": groups("field"),
        "periods": groups("period"),
    }


def evaluate(
    path: Path, base: Path | None = None, log: Callable[[str], None] = lambda _: None
) -> dict[str, Any]:
    """Verify all inputs before the first search, then compare both catalogs."""
    # Python has already loaded this code. Later edits must not be reported.
    ranker = ranker_sha256()
    cases, recorded = load_recording(title_hints.RECORDING.read_bytes())
    log("Verifying the export and loading its index")
    atlas = open_catalog(path)
    check_manifest(path, atlas)
    if atlas.works <= BASE_SIZE:
        raise ValueError(f"{path.name} contains no additional works")
    check_targets(atlas.index, cases)
    versions = {path: atlas.directory.name}
    before, repeated = recorded, None
    if base is not None:
        # Separate the effect of newer code from the effect of more works.
        smaller = open_catalog(base)
        if smaller.works != BASE_SIZE:
            raise ValueError(f"{base.name} is not the recorded base export")
        check_targets(smaller.index, cases)
        versions[base] = smaller.directory.name
        log("Repeating the recorded searches on the base")
        before, _ = run(smaller, cases, log)
        repeated = {
            name: {
                "different_rank": sum(
                    old.rank != new.rank
                    for old, new in zip(recorded[name], before[name], strict=True)
                ),
                "different_first_result": sum(
                    old.first_id != new.first_id
                    for old, new in zip(recorded[name], before[name], strict=True)
                ),
            }
            for name in METHODS
        }
        del smaller
        check_unchanged(ranker, versions)
    log("Searching the larger export")
    after, timing = run(atlas, cases, log)
    comparison = report(atlas, cases, before, after)
    check_unchanged(ranker, versions)
    return {
        "protocol": evaluator.PROTOCOL,
        "recording_sha256": RECORDING_SHA256,
        "queries": len(cases),
        "base": {"size": BASE_SIZE, "sha256": title_hints.METADATA["sha256"]},
        "atlas": {
            "size": atlas.works,
            "sha256": atlas.sha256,
            "index": atlas.directory.name,
        },
        "ranker_sha256": ranker,
        "sqlite": sqlite3.sqlite_version,
        "numpy": np.__version__,
        "base_ranks": "recording" if base is None else "current code",
        "current_code_against_recording": repeated,
        "search_time": timing,
        **comparison,
    }


def _log(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def main() -> None:
    """Print one JSON report without titles, queries or work IDs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/atlas.jsonl"))
    parser.add_argument(
        "--base",
        type=Path,
        help="Also repeat the searches on data/extended.jsonl with the current code",
    )
    args = parser.parse_args()
    try:
        output = evaluate(
            args.corpus, args.base, _log
        )
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    sys.stdout.write(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
