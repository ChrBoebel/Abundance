"""Measure search latency on an existing index and check it against full scans.

The script only reads. It needs a finished index directory, for example
`python -m evals.atlas_latency ~/.cache/abundance/scholar/<generation> --verify`.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from pathlib import Path
from typing import Any

from abundance_research import scholar
from abundance_research.scholar import Scholar
from abundance_research.scholar_vectors import Vectors

# General topics from narrow to very broad, and the paths the interface uses.
CASES: list[dict[str, Any]] = [
    {"q": ""},
    {"q": "", "since": 2020, "oa": True},
    {"q": "", "sort": "year"},
    {"q": "Deep Learning"},
    {"q": "Deep Learning", "offset": 100, "limit": 50},
    {"q": "Deep Learning", "since": 2022, "oa": True},
    {"q": "Deep Learning", "method": "lexical"},
    {"q": "Climate Change", "sort": "citations"},
    {"q": "Neuroplasticity"},
    {"q": "hybrid work from home productivity attrition turnover"},
    {"q": "effects of climate change on human health"},
    {"q": "what is the impact of social media on mental health"},
    {"q": "science"},
    {"q": '"deep learning"'},
    {"q": "unknownwordzzz"},
]


def _resident_gb() -> float:
    """Return private memory, which excludes the shared page cache."""
    for line in Path("/proc/self/status").read_text("ascii").splitlines():
        if line.startswith("RssAnon"):
            return round(int(line.split()[1]) / 1e6, 2)
    return 0.0


def _timed(index: Scholar, case: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    start = time.perf_counter()
    result = index.search(**case, profile=True)
    return (time.perf_counter() - start) * 1000, result


def without_memory(index: Scholar, directory: Path) -> Scholar:
    """Copy an index that scans all vectors and leaves BM25 to SQLite."""
    plain = copy(index)
    plain._shortlists = []
    # The shared mapping expects scattered reads, which makes scans very slow.
    plain.vectors = Vectors(directory)
    plain._common = scholar._CommonTerms()
    return plain


def measure(directory: Path, repeat: int, parallel: int, verify: bool) -> dict[str, Any]:
    """Time every case alone, then all of them with parallel requests."""
    start = time.perf_counter()
    index = Scholar(directory)
    loaded = time.perf_counter() - start
    index.warmed.wait()
    report: dict[str, Any] = {
        "works": len(index.meta),
        "load_s": round(loaded, 1),
        "warm_s": round(time.perf_counter() - start, 1),
        "private_memory_gb": _resident_gb(),
        "cases": [],
    }
    plain = without_memory(index, directory)
    for case in CASES:
        runs = [_timed(index, case) for _ in range(repeat)]
        times = [duration for duration, _ in runs]
        row = {
            **case,
            "total": runs[0][1]["total"],
            "first_ms": round(times[0]),
            "median_ms": round(statistics.median(times)),
        }
        if verify:
            duration, expected = _timed(plain, case)
            row["full_scan_ms"] = round(duration)
            row["equal"] = all(result == expected for _, result in runs)
        report["cases"].append(row)
    with ThreadPoolExecutor(parallel) as pool:
        times = sorted(pool.map(lambda case: _timed(index, case)[0], CASES))
    report["parallel"] = {
        "requests": parallel,
        "median_ms": round(statistics.median(times)),
        "max_ms": round(times[-1]),
    }
    return report


def main() -> None:
    """Print one JSON report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--parallel", type=int, default=4)
    parser.add_argument("--verify", action="store_true", help="compare with full scans")
    args = parser.parse_args()
    if not (args.directory / "filters-v2.npz").is_file():
        parser.error("Not a finished index directory")
    report = measure(args.directory, args.repeat, args.parallel, args.verify)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    if not all(row.get("equal", True) for row in report["cases"]):
        raise SystemExit("Results differ from a full scan")


if __name__ == "__main__":
    main()
