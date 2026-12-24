"""Compare lexical search with two E5 models on 40 fixed questions.

The vectors must exist already, see `abundance_research.adapters.passage_vectors`.
Only `--live-openrouter` contacts a service, and it sends nothing but these questions.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.adapters.openrouter_embeddings import (
    SPACE,
    OpenRouterEncoder,
    cost_bound,
)
from abundance_research.adapters.passage_vectors import VERSION, EmbeddingError
from abundance_research.application.errors import ResearchFailure
from evals.rag_demo import BACKEND, CORPUS, TOP, evaluate

SETS = {"questions": "rag_questions.json", "transfer": "rag_transfer.json"}
# The published numbers hold for exactly these files.
SHA256 = {
    "rag-sample.jsonl": "519af797ab471ddeac8f6821e87df6d4cdbf647cf2e57dfe1e6e7af0a9d97970",
    "rag_questions.json": "7d0535e4d419053e7d4fdd7cfd847ea04c16cf3828cf5234d51db89cd08f4aef",
    "rag_transfer.json": "af22a20054a7be2de6e65001b42593495694ad71e506fe0f0ada141775014694",
}
METRICS = ("hit@1", "hit@3", "multi_source_coverage@3", "empty_negative_controls")
BATCH = 8

Questions = dict[str, list[dict[str, Any]]]


def load() -> Questions:
    """Read the fixed question sets after checking every input file."""
    paths = [CORPUS, *(BACKEND / "evals" / name for name in SETS.values())]
    content = {path.name: path.read_bytes() for path in paths}
    if {name: sha256(raw).hexdigest() for name, raw in content.items()} != SHA256:
        raise EmbeddingError(
            "The corpus or a question set differs from the measured files"
        )
    return {label: json.loads(content[name]) for label, name in SETS.items()}


def open_source(
    expected: str | None, encoder: OpenRouterEncoder | None = None
) -> LocalCorpusEvidenceSource:
    """Open the bundled notes and require the named vectors, without any request."""
    source = LocalCorpusEvidenceSource(CORPUS, embeddings=encoder)
    version = source.vector_version()
    if expected is None:
        source._vectors = None  # The baseline must ignore vectors that exist.
    elif version != expected:
        raise EmbeddingError(f"No usable vectors for {expected}. Build them first")
    return source


def report(
    name: str, sets: Questions, source: LocalCorpusEvidenceSource, expected: str | None
) -> None:
    """Print one row per question set unless the search lost its vectors."""
    rows = []
    for label, items in sets.items():
        result = evaluate(items, lambda question: source.retrieve(question, limit=TOP))
        cells = ["{}/{}".format(*result[metric]) for metric in METRICS]
        rows.append(f"{name:<30}{label:<11}" + "".join(f"{cell:>10}" for cell in cells))
    if source.vector_version() != expected:
        raise EmbeddingError(f"{name} fell back to lexical search. No result reported")
    sys.stdout.write("\n".join(rows) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Finish every check before the first paid request."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live-openrouter", action="store_true", help="Allow paid embedding requests"
    )
    parser.add_argument("--max-cost-usd", type=float, help="Required limit for them")
    args = parser.parse_args(argv)
    if args.live_openrouter != (args.max_cost_usd is not None):
        parser.error("--live-openrouter and --max-cost-usd belong together")
    try:
        sets = load()
        queries = [item["question"] for items in sets.values() for item in items]
        lexical, small = open_source(None), open_source(VERSION)
        if args.live_openrouter:
            bound = sum(cost_bound(query, query=True) for query in queries)
            # Written this way, NaN is rejected as well.
            if not bound <= args.max_cost_usd < float("inf"):
                raise EmbeddingError(f"The run may cost up to {bound:.6f} USD")
            encoder = OpenRouterEncoder(
                os.environ.get("OPENROUTER_API_KEY", ""), max_cost_usd=args.max_cost_usd
            )
            large = open_source(SPACE.version, encoder)

        titles = ("Hit@1", "Hit@3", "Multi@3", "Controls")
        header = "".join(f"{title:>10}" for title in titles)
        sys.stdout.write(f"{'Method':<30}{'Set':<11}{header}\n")
        report("FTS5", sets, lexical, None)
        report("FTS5 + E5-small, local", sets, small, VERSION)
        if args.live_openrouter:
            try:
                # The encoder remembers these, so the evaluation sends nothing more.
                for start in range(0, len(queries), BATCH):
                    encoder.encode(queries[start : start + BATCH], query=True)
                report("FTS5 + E5-large, OpenRouter", sets, large, SPACE.version)
            finally:
                usage = encoder.take_usage().add(large.drain_usage())
                cost = (
                    "unknown" if usage.cost_usd is None else f"{usage.cost_usd:.8f} USD"
                )
                sys.stdout.write(
                    f"OpenRouter: {usage.model_calls} requests, "
                    f"{usage.input_tokens} tokens, cost {cost}\n"
                )
    except (EmbeddingError, ResearchFailure) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    except OSError as exc:  # Its message would contain a path.
        sys.stderr.write(
            f"Error: a local file is not readable ({type(exc).__name__})\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
