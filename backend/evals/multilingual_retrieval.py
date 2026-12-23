"""Measure title retrieval on German questions fixed before the E5 evaluation."""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from pathlib import Path
from statistics import mean

from abundance_research.scholar import Method, Scholar
from abundance_research.scholar_eval import metrics
from abundance_research.scholar_index import build, generation
from abundance_research.scholar_multilingual import digest

QUESTIONS = Path(__file__).with_name("scholar_de.json")


def evaluate(
    index: Scholar, method: Method, *, details: bool = False, translate: bool = False
) -> dict:
    """Compare top five works with the known target IDs for each query."""
    rows = []
    for case in json.loads(QUESTIONS.read_text("utf-8")):
        query = case["query"]
        if translate:
            if not index.translator or method != "semantic":
                raise ValueError(
                    "Translated evaluation needs E5 and a local translator"
                )
            query = index.translator.translate(query)
        result = index.search(q=query, limit=5, method=method)
        titles = [paper["id"] for paper in result["items"]]
        recall, ndcg = metrics(titles, set(case["targets"]), 5)
        rows.append(
            {
                "query": case["query"],
                **({"translatedQuery": query} if translate else {}),
                "top5": titles,
                "targets": case["targets"],
                "recall": recall,
                "ndcg": ndcg,
            }
        )
    return {
        "queries": len(rows),
        "hits": sum(row["recall"] > 0 for row in rows),
        "Recall@5": mean(row["recall"] for row in rows),
        "nDCG@5": mean(row["ndcg"] for row in rows),
        **({"details": rows} if details else {}),
    }


def main() -> None:
    """Run on a prepared sample, with no network or paid requests."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/sample.jsonl"))
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    index = Scholar(build(args.corpus, generation(args.corpus)))
    if index.neural is None:
        parser.error("Build multilingual vectors for the selected corpus first.")
    with closing(index.connect()) as db:
        ids = {x[0] for x in db.execute("SELECT id FROM papers")}
    cases = json.loads(QUESTIONS.read_text("utf-8"))
    if missing := {
        target for case in cases for target in case["targets"] if target not in ids
    }:
        parser.error(f"Missing target works: {sorted(missing)}")
    methods: tuple[Method, ...] = ("lexical", "hybrid", "semantic")
    output: dict[str, object] = {
        "size": len(index.meta),
        "sha256": digest(args.corpus),
        **{method: evaluate(index, method, details=args.details) for method in methods},
    }
    if index.translator is not None:
        output["translated"] = evaluate(
            index, "semantic", details=args.details, translate=True
        )
    sys.stdout.write(json.dumps(output, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
