"""Replay a blinded, title-only comparison without downloading the index or model."""

from __future__ import annotations

import argparse
import json
import math
import sys
from itertools import combinations
from pathlib import Path
from statistics import mean, median
from typing import Any

POOL = Path(__file__).with_name("title_pool_de.json")
QUESTIONS = Path(__file__).with_name("scholar_de.json")
METHODS = ("lexical", "hybrid", "semantic")


def dcg(grades: list[int]) -> float:
    """Discount lower ranks and give direct matches more gain than related titles."""
    return sum((2**grade - 1) / math.log2(i + 2) for i, grade in enumerate(grades[:5]))


def score(grades: dict[str, int], ranking: list[str]) -> dict[str, float]:
    """Score only fully judged results, with the ideal ordering from the entire pool."""
    if len(ranking) != len(set(ranking)) or len(ranking) > 5:
        raise ValueError("Expected up to five distinct work IDs per ranking")
    if missing := set(ranking) - grades.keys():
        raise ValueError(f"Unjudged titles require new assessments: {sorted(missing)}")
    values = [grades[work] for work in ranking]
    ideal = dcg(sorted(grades.values(), reverse=True))
    return {
        "direct@5": values.count(2) / 5,
        "related_or_direct@5": sum(grade >= 1 for grade in values) / 5,
        "nDCG@5": dcg(values) / ideal if ideal else 0,
        "direct_hit": int(2 in values),
    }


def evaluate(pool: dict[str, Any], *, details: bool = False) -> dict[str, Any]:
    """Check coverage against the fixed questions and expose inter-run agreement."""
    questions = json.loads(QUESTIONS.read_text("utf-8"))
    results: dict[str, list[dict[str, float]]] = {name: [] for name in METHODS}
    votes: list[list[int]] = []
    for case, item in zip(questions, pool["cases"], strict=True):
        if case["query"] != item["query"] or set(item["top5"]) != set(METHODS):
            raise ValueError("Questions or methods differ from the evaluation protocol")
        union = set(case["targets"]).union(*item["top5"].values())
        if set(item["candidates"]) != union:
            raise ValueError("Candidate pool must cover the targets and all ranked IDs")
        grades = {}
        for work, candidate in item["candidates"].items():
            labels = candidate["votes"]
            if (
                len(labels) != 3
                or any(type(v) is not int or v not in (0, 1, 2) for v in labels)
                or not candidate["title"].strip()
            ):
                raise ValueError(f"Invalid judgments for {work}")
            votes.append(labels)
            grades[work] = int(median(labels))
        for method in METHODS:
            results[method].append(score(grades, item["top5"][method]))

    output: dict[str, Any] = {
        "corpus_sha256": pool["corpus_sha256"],
        "questions": len(questions),
        "judged_pairs": len(votes),
        "unanimous": sum(len(set(row)) == 1 for row in votes),
        "pairwise_agreement": mean(
            a == b for row in votes for a, b in combinations(row, 2)
        ),
    }
    for method, rows in results.items():
        output[method] = {
            "questions_with_direct_hit": sum(int(row["direct_hit"]) for row in rows),
            **{
                key: mean(row[key] for row in rows)
                for key in ("direct@5", "related_or_direct@5", "nDCG@5")
            },
        }
        if details:
            output[method]["details"] = [
                {"query": case["query"], **row}
                for case, row in zip(questions, rows, strict=True)
            ]
    return output


def main() -> None:
    """Print scores from the recorded rankings or verify an exact live replay."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true")
    parser.add_argument(
        "--compare", type=Path, help="Check multilingual_retrieval --details output"
    )
    args = parser.parse_args()
    pool = json.loads(POOL.read_text("utf-8"))
    result = evaluate(pool, details=args.details)
    if args.compare:
        replay = json.loads(args.compare.read_text("utf-8"))
        if replay.get("sha256") != pool["corpus_sha256"]:
            parser.error("Corpus fingerprint differs from the frozen evaluation")
        for method in METHODS:
            expected = [(case["query"], case["top5"][method]) for case in pool["cases"]]
            actual = [(row["query"], row["top5"]) for row in replay[method]["details"]]
            if expected != actual:
                parser.error(f"{method} rankings differ from the recorded top five")
        result["replay_matches"] = True
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
