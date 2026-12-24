"""Measure exact short-title retrieval against BM25 on identical phrase matches."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from contextlib import closing
from heapq import nsmallest
from pathlib import Path
from typing import Any

from abundance_research.scholar import Scholar
from abundance_research.scholar_index import build, generation, tokens

SAMPLE = Path(__file__).parents[1] / "data/sample.jsonl"
PROTOCOL = "quoted-titles-v1"


class _PhraseOnly(Scholar):
    def _promote_complete_titles(self, db, eligible, scores, terms) -> None:
        """Leave the original BM25 ordering untouched."""


def select(index: Scholar, sample: Path = SAMPLE) -> dict[str, list[tuple[str, str]]]:
    """Pair a diagnostic set with a disjoint transfer check of up to ten works per field."""
    with sample.open("rb") as stream:
        seeds = {row["id"]: row["title"] for row in map(json.loads, stream)}
    examples = [(key, title) for key, title in seeds.items() if len(title.split()) <= 3]
    fields: dict[str, list[tuple[str, str]]] = {name: [] for name in index.fields}
    found: set[str] = set()
    with closing(index.connect()) as db:
        for key, title, field in db.execute("SELECT id, title, field FROM papers"):
            if key in seeds:
                if seeds[key] == title:
                    found.add(key)
            elif (
                len(title) <= 254
                and 2 <= len(title.split()) <= 3
                and 2 <= len(tokens(title)) <= 16
            ):
                fields[field].append((key, title))
    if seeds.keys() != found:
        raise ValueError("Missing or changed sample records")
    if not all(fields.values()):
        raise ValueError("Expected eligible works in every field outside the sample")

    def priority(row: tuple[str, str]) -> bytes:
        return hashlib.sha256(f"{PROTOCOL}:{row[0]}".encode()).digest()

    return {
        "sample": examples,
        "transfer": [
            row for rows in fields.values() for row in nsmallest(10, rows, key=priority)
        ],
    }


def evaluate(path: Path) -> dict[str, Any]:
    """Count work IDs and normalized titles separately to expose ambiguous names."""
    version = generation(path)
    directory = build(path, version)
    index = Scholar(directory)
    reference = _PhraseOnly(directory)
    report: dict[str, Any] = {"protocol": PROTOCOL, "works": len(index.meta)}
    for cohort, cases in select(index).items():
        rows = []
        for key, title in cases:
            query = f"„{title}“"
            baseline, result = [
                s.search(query, method="lexical", limit=6) for s in (reference, index)
            ]
            if baseline["total"] != result["total"]:
                raise ValueError("Phrase admission changed between methods")
            row: dict[str, int] = {}
            for method, page in (("bm25", baseline), ("promoted", result)):
                items = page["items"]
                if not items:
                    raise ValueError(f"No phrase hits for {key}")
                row[f"{method}_id_at_1"] = int(items[0]["id"] == key)
                row[f"{method}_id_at_6"] = int(any(w["id"] == key for w in items))
                row[f"{method}_title_at_1"] = int(
                    tokens(items[0]["title"]) == tokens(title)
                )
            rows.append(row)
        report[cohort] = {
            "questions": len(rows),
            **{name: sum(row[name] for row in rows) for name in rows[0]},
        }
    if generation(path) != version:
        raise OSError("Corpus replaced while reading")
    return report


def main() -> None:
    """Compare phrase retrieval before and after complete-title promotion."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus", type=Path, default=SAMPLE.with_name("catalog.jsonl.xz")
    )
    args = parser.parse_args()
    sys.stdout.write(json.dumps(evaluate(args.corpus), indent=2) + "\n")


if __name__ == "__main__":
    main()
