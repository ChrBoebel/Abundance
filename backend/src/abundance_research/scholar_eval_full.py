"""Measure known-item retrieval from incomplete title hints on the full import."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from contextlib import closing
from copy import copy
from dataclasses import asdict, dataclass
from heapq import nsmallest
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np

from .scholar import Method, Scholar
from .scholar_eval import JUDGMENTS
from .scholar_index import build, generation
from .scholar_vectors import Vectors

# Freeze query construction independently of future changes to the ranker.
PROTOCOL = "title-hints-v1"
STOP = set("and are for from the with".split())
PERIODS = ((1800, 2019), (2020, 2023), (2024, 2026))
SPLITS = {"dev": slice(0, 5), "test": slice(5, 15)}
K = 10


@dataclass(frozen=True)
class Query:
    """Describe a simulated request and its single target."""

    target: str
    title: str
    field: str
    period: str
    query: str


@dataclass(frozen=True)
class Result:
    """Record a one-based target rank, or a miss, and the leading alternative."""

    rank: int | None
    first_id: str | None
    first_title: str | None

    @property
    def reciprocal(self) -> float:
        """Return zero for a miss at the retrieval cutoff."""
        return 1 / self.rank if self.rank else 0.0


@dataclass(frozen=True)
class Pair:
    """Compare both methods on the exact same request."""

    case: Query
    baseline: Result
    hybrid: Result


class _NoNeighbors(Vectors):
    """Suppress neighbors while retaining title reranking and no-vector fallback."""

    def similarities(self, query: str | int) -> np.ndarray | None:
        scores = super().similarities(query)
        return None if scores is None else np.zeros_like(scores)


def _digest(key: str) -> bytes:
    return hashlib.sha256(f"{PROTOCOL}:{key}".encode()).digest()


def _words(title: str) -> list[str]:
    return list(
        dict.fromkeys(
            word
            for word in re.findall(r"[^\W_]+", title.lower())
            if word.isalpha() and 3 <= len(word) <= 40 and word not in STOP
        )
    )


def select(index: Scholar, split: str) -> tuple[list[Query], int]:
    """Draw disjoint, balanced sets by work ID regardless of import order."""
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {
        (field, f"{start}-{end}"): []
        for field in index.fields
        for start, end in PERIODS
    }
    excluded = set.union(*JUDGMENTS.values())
    with closing(index.connect()) as db:
        for key, title, field, year in db.execute(
            "SELECT id,title,field,year FROM papers"
        ):
            if key in excluded or len(_words(title)) < 6:
                continue
            for start, end in PERIODS:
                if start <= year <= end:
                    groups[field, f"{start}-{end}"].append((key, title))
                    break

    cases = []
    subset = SPLITS[split]
    for (field, period), rows in groups.items():
        if len(rows) < subset.stop:
            raise ValueError(f"Need {subset.stop} eligible works in {field}, {period}")
        selected = nsmallest(subset.stop, rows, key=lambda row: _digest(row[0]))
        for target, title in selected[subset]:
            words = _words(title)
            keep = set(
                nsmallest(3, words, key=lambda word: _digest(f"{target}:{word}"))
            )
            query = " ".join(word for word in words if word in keep)
            cases.append(Query(target, title, field, period, query))
    return cases, sum(map(len, groups.values()))


def retrieve(index: Scholar, case: Query, method: Method) -> Result:
    """Search the entire index without passing field, year or target ID."""
    hits = index.search(q=case.query, method=method, limit=K)["items"]
    rank = next((i for i, hit in enumerate(hits, 1) if hit["id"] == case.target), None)
    if not hits:
        return Result(None, None, None)
    return Result(rank, hits[0]["id"], hits[0]["title"])


def scores(results: list[Result]) -> dict[str, float]:
    """Average single-target success and reciprocal rank over all queries."""
    return {
        "Hit@1": mean(r.rank == 1 for r in results),
        "Hit@5": mean(r.rank is not None and r.rank <= 5 for r in results),
        f"MRR@{K}": mean(r.reciprocal for r in results),
    }


def summary(pairs: list[Pair], baseline: str = "lexical") -> dict[str, Any]:
    """Report within-query gains and losses, treating misses as tied for last."""
    deltas = [p.hybrid.reciprocal - p.baseline.reciprocal for p in pairs]
    return {
        "queries": len(pairs),
        baseline: scores([p.baseline for p in pairs]),
        "hybrid": scores([p.hybrid for p in pairs]),
        "hybrid_wins": sum(d > 0 for d in deltas),
        "ties": deltas.count(0),
        f"{baseline}_wins": sum(d < 0 for d in deltas),
        f"hybrid_minus_{baseline}_MRR@{K}": mean(deltas),
    }


def interval(pairs: list[Pair]) -> list[float]:
    """Bootstrap a paired 95% percentile interval for the difference in MRR."""
    groups: dict[tuple[str, str], list[float]] = {}
    for pair in pairs:
        key = pair.case.field, pair.case.period
        groups.setdefault(key, []).append(
            pair.hybrid.reciprocal - pair.baseline.reciprocal
        )
    rng = np.random.default_rng(42)
    totals = np.zeros(2000)
    for deltas in groups.values():
        totals += rng.choice(deltas, size=(len(totals), len(deltas))).sum(axis=1)
    return np.quantile(totals / len(pairs), [0.025, 0.975]).tolist()


def evaluate(
    path: Path, split: str, details: bool, baseline: str = "lexical"
) -> dict[str, Any]:
    """Run the full-import evaluation and identify the exact corpus bytes."""
    version = generation(path)
    directory = build(path, version)
    index = Scholar(directory)
    reference = index
    method: Method = "lexical"
    if baseline == "no_neighbors":
        reference = copy(index)
        reference.vectors = _NoNeighbors(directory)
        method = "hybrid"
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if generation(path) != version:
        raise OSError("Corpus replaced while reading")
    cases, eligible = select(index, split)
    pairs = [
        Pair(case, retrieve(reference, case, method), retrieve(index, case, "hybrid"))
        for case in cases
    ]
    output = {
        "protocol": PROTOCOL,
        "split": split,
        "sha256": digest.hexdigest(),
        "size": len(index.meta),
        "eligible": eligible,
        **summary(pairs, baseline),
        f"hybrid_minus_{baseline}_MRR@{K}_95pct": interval(pairs),
        "fields": {
            name: summary([p for p in pairs if p.case.field == name], baseline)
            for name in index.fields
        },
        "periods": {
            name: summary([p for p in pairs if p.case.period == name], baseline)
            for name in sorted({p.case.period for p in pairs})
        },
    }
    if details:
        output["details"] = [
            {
                "case": asdict(p.case),
                baseline: asdict(p.baseline),
                "hybrid": asdict(p.hybrid),
            }
            for p in pairs
        ]
    return output


def main() -> None:
    """Evaluate the specified import without silently falling back to the sample."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/works.jsonl"))
    parser.add_argument("--split", choices=SPLITS, default="test")
    parser.add_argument(
        "--baseline",
        choices=("lexical", "no_neighbors"),
        default="lexical",
        help="Compare with raw BM25 or hybrid reranking without vector neighbors",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="Include all queries, target ranks and first results",
    )
    args = parser.parse_args()
    if not args.corpus.is_file():
        parser.error(
            f"Missing corpus {args.corpus}. Run scripts/ingest_openalex.py first."
        )
    output = evaluate(args.corpus, args.split, args.details, args.baseline)
    sys.stdout.write(json.dumps(output, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
