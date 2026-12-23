"""Measure ranked retrieval against the shipped sample's fixed OpenAlex targets."""

from __future__ import annotations

import argparse
import json
import math
import sys
from contextlib import closing
from pathlib import Path
from statistics import mean

from .scholar import Method, Scholar
from .scholar_index import build, generation

# Binary judgments for specific information needs. Several works have both
# proceedings and preprint records. Both are relevant to the image query.
JUDGMENTS = {
    "attention is all you need": {"W2626778328"},
    "protein folding prediction": {"W3177828909", "W4396721167"},
    "image classification networks": {
        "W2194775991",
        "W1686810756",
        "W3094502228",
        "W3119786062",
    },
    "carbon dioxide capture": {"W3093358822", "W4392583405", "W4405394668"},
    "mental health during covid": {
        "W3012832369",
        "W3015197879",
        "W3047898105",
        "W3015658132",
        "W3118826438",
    },
    "IPCC sixth assessment": {"W3216798413", "W4382363623", "W4382362038"},
    "early Alzheimer therapy trials": {"W4310461604", "W4384522480"},
    "convolutional segmentation": {"W1901129140", "W1903029394"},
    "low rank adaptation": {"W3168867926"},
    "chemistry language models": {"W4389991792", "W4396723768"},
}


def metrics(results: list[str], relevant: set[str], k: int) -> tuple[float, float]:
    """Compute recall and normalized discounted cumulative gain at rank k."""
    weights = [1 / math.log2(i + 2) for i in range(k)]
    hits = [weights[i] for i, key in enumerate(results[:k]) if key in relevant]
    return len(hits) / len(relevant), sum(hits) / sum(weights[: len(relevant)])


def evaluate(index: Scholar, method: Method, k: int) -> dict[str, float]:
    """Macro-average the binary metrics across all queries."""
    results = []
    for query, relevant in JUDGMENTS.items():
        page = index.search(q=query, method=method, limit=k)
        results.append(metrics([p["id"] for p in page["items"]], relevant, k))
    return {
        f"Recall@{k}": mean(x for x, _ in results),
        f"nDCG@{k}": mean(y for _, y in results),
    }


def main() -> None:
    """Compare lexical and hybrid retrieval on the sample or an explicit corpus."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/sample.jsonl"))
    path = parser.parse_args().corpus
    if not path.is_file():
        parser.error(f"Missing corpus {path}")
    index = Scholar(build(path, generation(path)))
    with closing(index.connect()) as db:
        ids = {row[0] for row in db.execute("SELECT id FROM papers")}
    missing = set.union(*JUDGMENTS.values()) - ids
    if missing:
        raise ValueError(f"Unknown evaluation targets: {sorted(missing)}")
    output = {
        "queries": len(JUDGMENTS),
        "size": len(index.meta),
        "lexical": evaluate(index, "lexical", 5),
        "hybrid": evaluate(index, "hybrid", 5),
    }
    sys.stdout.write(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
