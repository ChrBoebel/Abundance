"""Compare Abundance rankers on the BEIR SCIDOCS direct-citation test set."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import TextIOWrapper
from itertools import combinations
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

from abundance_research.scholar import Method, Scholar, _query_terms
from abundance_research.scholar_eval import metrics
from abundance_research.scholar_index import build, generation
from abundance_research.scholar_multilingual import (
    VERSION,
    Encoder,
    build_embeddings,
    digest,
)

SHA256 = "96640201687767c9b1fcc5af7a80b90fb325b37fa25329c2586c25edcfa17ef1"
METHODS: tuple[Method, ...] = ("lexical", "hybrid", "semantic")
K = 10


@dataclass(frozen=True)
class Dataset:
    """Keep title strings separate from the test labels."""

    titles: dict[str, str]
    queries: dict[str, str]
    positives: dict[str, set[str]]
    judgments: int


def _titles(source: ZipFile, name: str, column: str) -> dict[str, str]:
    result: dict[str, str] = {}
    with source.open(name) as stream:
        for line in stream:
            row = json.loads(line)
            key, title = row["_id"], row[column]
            if not key or key in result or not title.strip():
                raise ValueError(f"Invalid or duplicate record in {name}")
            result[key] = title
    return result


def load(archive: Path) -> Dataset:
    """Verify the original release before reading only the three named members."""
    if digest(archive) != SHA256:
        raise ValueError("Unexpected SCIDOCS archive SHA-256")
    with ZipFile(archive) as source:
        titles = _titles(source, "scidocs/corpus.jsonl", "title")
        queries = _titles(source, "scidocs/queries.jsonl", "text")
        positives: dict[str, set[str]] = {key: set() for key in queries}
        seen: set[tuple[str, str]] = set()
        with TextIOWrapper(source.open("scidocs/qrels/test.tsv"), "utf-8") as file:
            rows = csv.reader(file, delimiter="\t")
            if next(rows, []) != ["query-id", "corpus-id", "score"]:
                raise ValueError("Unexpected SCIDOCS judgment header")
            for query, doc, score in rows:
                if (
                    query not in queries
                    or doc not in titles
                    or score not in {"0", "1"}
                    or (query, doc) in seen
                ):
                    raise ValueError("Invalid or duplicate SCIDOCS judgment")
                seen.add((query, doc))
                if score == "1":
                    positives[query].add(doc)
    if not queries or not all(positives.values()):
        raise ValueError("Each query needs a positive citation")
    return Dataset(titles, queries, positives, len(seen))


def write_corpus(titles: dict[str, str], path: Path) -> None:
    """Supply neutral metadata and a fixed tie order independent of the labels."""
    with path.open("w", encoding="utf-8") as file:
        for key in sorted(titles):
            paper = {
                "id": key,
                "title": titles[key],
                "year": 0,
                "citations": 0,
                "openAccess": None,
                "doi": "",
                "venue": "",
                "field": "",
                "keywords": [],
                "authors": [],
                "references": [],
            }
            file.write(json.dumps(paper, ensure_ascii=False) + "\n")


def paired(before: list[float], after: list[float]) -> dict:
    """Bootstrap the mean nDCG change with the query as the sampling unit."""
    differences = np.array(after) - np.array(before)
    rng = np.random.default_rng(42)
    draws = rng.choice(differences, size=(2000, len(differences))).mean(axis=1)
    return {
        "difference": float(differences.mean()),
        "interval95": np.quantile(draws, [0.025, 0.975]).tolist(),
        "wins": int((differences > 0).sum()),
        "ties": int((differences == 0).sum()),
        "losses": int((differences < 0).sum()),
    }


def _build_index(titles: dict[str, str], temp: str) -> Path:
    path = Path(temp, "titles.jsonl")
    write_corpus(titles, path)
    previous = os.environ.get("SCHOLAR_CACHE_DIR")
    try:
        os.environ["SCHOLAR_CACHE_DIR"] = temp
        return build(path, generation(path))
    finally:
        if previous is None:
            del os.environ["SCHOLAR_CACHE_DIR"]
        else:
            os.environ["SCHOLAR_CACHE_DIR"] = previous


def evaluate(index: Scholar, data: Dataset, *, details: bool = False) -> dict:
    """Search the full title index, preserving misses in every denominator."""
    ids = sorted(data.queries)
    output = {
        "protocol": "scidocs-titles-v1",
        "archive_sha256": SHA256,
        "encoder": VERSION,
        "size": len(data.titles),
        "queries": len(ids),
        "judgments": data.judgments,
        "positives": sum(map(len, data.positives.values())),
        "over_256_chars": sum(len(q) > 256 for q in data.queries.values()),
        "over_16_terms": sum(
            len(_query_terms(q, "lexical")[0]) > 16 for q in data.queries.values()
        ),
        "self_overlap": len(data.titles.keys() & data.queries.keys()),
    }
    ndcg: dict[Method, list[float]] = {}
    for method in METHODS:
        scores = []
        rankings = {}
        for key in ids:
            page = index.search(q=data.queries[key], method=method, limit=K + 1)
            top = [p["id"] for p in page["items"] if p["id"] != key][:K]
            rankings[key] = top
            scores.append(metrics(top, data.positives[key], K))
        ndcg[method] = [gain for _, gain in scores]
        hits = sum(recall > 0 for recall, _ in scores)
        output[method] = {
            "nDCG@10": mean(ndcg[method]),
            "Recall@10": mean(recall for recall, _ in scores),
            "Hit@10": hits / len(ids),
            "hits": hits,
            "empty": sum(not top for top in rankings.values()),
            **({"top10": rankings} if details else {}),
        }
    output["paired_nDCG@10"] = {
        f"{b}_minus_{a}": paired(ndcg[a], ndcg[b]) for a, b in combinations(METHODS, 2)
    }
    return output


def main() -> None:
    """Build a disposable index and emit one JSON report on standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Local BEIR scidocs.zip")
    parser.add_argument("--details", action="store_true", help="Include ranked IDs")
    parser.add_argument(
        "--download-model", action="store_true", help="Fetch missing E5 files"
    )
    args = parser.parse_args()
    try:
        data = load(args.archive)
        with TemporaryDirectory(prefix="scidocs-") as temp:
            directory = _build_index(data.titles, temp)
            with redirect_stdout(sys.stderr):
                build_embeddings(directory, Encoder(download=args.download_model))
            index = Scholar(directory)
            if index.neural is None:
                parser.error("Failed to load the E5 title matrix")
            result = evaluate(index, data, details=args.details)
    except ImportError:
        parser.error(
            'Install the multilingual extra with pip install -e ".[multilingual]"'
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    sys.stdout.write(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
