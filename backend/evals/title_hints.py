"""Replay recorded title-hint scores or export paired full-search results as CSV."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from abundance_research import scholar_eval_full as evaluator

RECORDING = Path(__file__).with_suffix(".csv")
METADATA = {
    "protocol": evaluator.PROTOCOL,
    "split": "test",
    "sha256": "042d94da4b23a7c3dc450c6f60d3149e2c412273e572181de86af10dca006d9b",
    "size": 603095,
    "eligible": 485540,
    "queries": 780,
}
BASELINES = ("lexical", "no_neighbors")
METHODS = (*BASELINES, "hybrid")
RANKS = {str(i) for i in range(1, evaluator.K + 1)}
UNSAFE = re.compile(r"^[\s\ufeff]*[=+@＝＋＠－-]|[\r\n\t]")
COLUMNS = [
    "target",
    "query",
    "field",
    "period",
    *(f"{name}_rank" for name in METHODS),
    "title",
    *(f"{name}_first_id" for name in METHODS),
]


def _result(row: dict[str, str], name: str) -> evaluator.Result:
    rank = row[f"{name}_rank"]
    first = row[f"{name}_first_id"]
    if rank and rank not in RANKS:
        raise ValueError(f"Invalid {name} rank for {row['target']}")
    if (rank == "1") != (first == row["target"]) or (rank and not first):
        raise ValueError(f"Inconsistent {name} first result for {row['target']}")
    if first and not re.fullmatch(r"W[0-9]+", first):
        raise ValueError(f"Invalid {name} first ID")
    return evaluator.Result(int(rank) if rank else None, first or None, None)


def replay(text: str) -> dict[str, Any]:
    """Validate all recorded strata and reuse the search evaluator's statistics."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != COLUMNS:
        raise ValueError("Unexpected title-hint columns")
    targets: set[str] = set()
    strata: Counter[tuple[str, str]] = Counter()
    comparisons: dict[str, list[evaluator.Pair]] = {name: [] for name in BASELINES}
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"Malformed CSV row {reader.line_num}")
        case = evaluator.Query(
            row["target"], row["title"], row["field"], row["period"], row["query"]
        )
        if (
            not case.title.strip()
            or not case.field.strip()
            or len(case.query.split()) != 3
        ):
            raise ValueError(f"Incomplete case for {case.target}")
        if not re.fullmatch(r"W[0-9]+", case.target) or case.target in targets:
            raise ValueError(f"Invalid or duplicate target {case.target}")
        targets.add(case.target)
        strata[case.field, case.period] += 1
        hybrid = _result(row, "hybrid")
        for name in BASELINES:
            comparisons[name].append(evaluator.Pair(case, _result(row, name), hybrid))

    fields = {field for field, _ in strata}
    split = evaluator.SPLITS["test"]
    expected = {
        (field, f"{a}-{b}"): split.stop - split.start
        for field in fields
        for a, b in evaluator.PERIODS
    }
    if len(fields) != 26 or strata != expected:
        raise ValueError("Incomplete or unbalanced field and period groups")
    return {
        name: {
            **evaluator.summary(pairs, name),
            f"hybrid_minus_{name}_MRR@{evaluator.K}_95pct": evaluator.interval(pairs),
        }
        for name, pairs in comparisons.items()
    }


def export(lexical: dict[str, Any], control: dict[str, Any]) -> str:
    """Join matching runs, then verify overall scores and paired intervals."""
    for run in (lexical, control):
        for key, value in METADATA.items():
            if run.get(key) != value:
                raise ValueError(f"Unexpected {key} for the extended test run")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for left, right in zip(lexical["details"], control["details"], strict=True):
        case = left["case"]
        if case != right["case"] or left["hybrid"] != right["hybrid"]:
            raise ValueError(
                f"Runs disagree on the case or hybrid result for {case['target']}"
            )
        results = (left["lexical"], right["no_neighbors"], left["hybrid"])
        cells = [
            case["target"],
            case["query"],
            case["field"],
            case["period"],
            *(result["rank"] for result in results),
            case["title"],
            *(result["first_id"] for result in results),
        ]
        if any(UNSAFE.search(str(cell)) for cell in cells):
            raise ValueError("Unsafe spreadsheet cell")
        writer.writerow(cells)
    text = out.getvalue()
    reports = replay(text)
    for name, run in zip(BASELINES, (lexical, control), strict=True):
        if any(run[key] != value for key, value in reports[name].items()):
            raise ValueError(f"Recorded ranks disagree with the {name} comparison")
    return text


def main() -> None:
    """Print scores from the bundled CSV or a new CSV from two detailed JSON files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export", type=Path, nargs=2, metavar=("LEXICAL", "NO_NEIGHBORS")
    )
    args = parser.parse_args()
    try:
        if args.export:
            lexical, control = (
                json.loads(path.read_text("utf-8")) for path in args.export
            )
            sys.stdout.buffer.write(export(lexical, control).encode("utf-8"))
        else:
            sys.stdout.write(
                json.dumps(replay(RECORDING.read_text("utf-8")), indent=2) + "\n"
            )
    except (OSError, KeyError, ValueError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
