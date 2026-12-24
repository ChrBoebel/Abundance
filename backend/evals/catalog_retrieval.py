"""Run the title-hints-v1 ranking test against the shipped offline catalog."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from abundance_research import scholar_eval_full

CATALOG = Path(__file__).resolve().parents[1] / "data/catalog.jsonl.xz"
# The evaluator hashes the archive, whereas the manifest hashes its contents.
SHA256 = "3ee91aa10109399f71f358900c13672e6fc75048446e071bc0d6840b2af3cf0b"
MINIMUM_FIRST = {"lexical": 650, "hybrid": 700}
MINIMUM_TOP_FIVE = 750


def evaluate(*, details: bool = False) -> dict[str, Any]:
    """Run both production rankers and count absolute hits on the same cases."""
    run = scholar_eval_full.evaluate(CATALOG, split="test", details=True)
    if run["sha256"] != SHA256 or run["size"] != 26000:
        raise ValueError(
            "Unexpected catalog release. Review its fingerprint and scores."
        )
    rows = run.pop("details")
    cases = [row["case"] for row in rows]
    groups = Counter((c["field"], c["period"]) for c in cases)
    fields = run.pop("fields")
    periods = [f"{a}-{b}" for a, b in scholar_eval_full.PERIODS]
    if (
        len(fields) != 26
        or run["queries"] != 780
        or len({c["target"] for c in cases}) != 780
        or groups != {(f, p): 10 for f in fields for p in periods}
    ):
        raise ValueError("Expected 10 distinct targets per field and period")
    run.update(fields=len(fields), periods=periods, queries_per_group=10)
    for method in MINIMUM_FIRST:
        ranks = [row[method]["rank"] for row in rows]
        run[method]["first"] = ranks.count(1)
        run[method]["top_five"] = sum(r is not None and r <= 5 for r in ranks)
    if details:
        run["details"] = rows
    return run


def main() -> None:
    """Print measured scores and optionally fail on a large retrieval regression."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--details", action="store_true", help="Include every ranked case"
    )
    parser.add_argument("--check", action="store_true", help="Enforce release minimums")
    args = parser.parse_args()
    try:
        run = evaluate(details=args.details)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    sys.stdout.write(json.dumps(run, indent=2, ensure_ascii=False) + "\n")
    if args.check:
        for method, first in MINIMUM_FIRST.items():
            for key, floor in (("first", first), ("top_five", MINIMUM_TOP_FIVE)):
                hits = run[method][key]
                if hits < floor:
                    sys.exit(f"{method} {key}: {hits} hits, expected at least {floor}")


if __name__ == "__main__":
    main()
