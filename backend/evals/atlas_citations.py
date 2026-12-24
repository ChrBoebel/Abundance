"""Test whether local E5 helps the catalog agent when it finds few works.

The title of a work is the query and the works it cites are the targets. All rules
were fixed before the first run, see `docs/atlas-citations.md`. The script needs a
finished index with E5 vectors. It builds and writes nothing, contacts no service
and prints only aggregates.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import sqlite3
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import numpy as np

from abundance_research import (
    scholar,
    scholar_index,
    scholar_multilingual,
    scholar_vectors,
)
from abundance_research.adapters import catalog as catalog_agent
from abundance_research.adapters import local_corpus
from abundance_research.adapters.catalog import CatalogAgent
from abundance_research.adapters.local_corpus import bibliographic_lead, question_terms
from abundance_research.application import policy, works
from abundance_research.application.errors import ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.domain import Lead, Origin, ResearchMode, ResearchUnit
from abundance_research.scholar import (
    Method,
    Scholar,
    ScholarCatalog,
    is_identifier,
    search_terms,
)
from abundance_research.scholar_index import corpus, generation, tokens
from abundance_research.scholar_multilingual import digest
from evals import scidocs, title_hints

PROTOCOL = "atlas-citations-v1"
SEED = "atlas-citations-v1"
CASES = 500
MIN_CITED = 3
THIN = 3
ADDED = 3
# The agent's own limits in the default mode of the app.
LIMIT = ResearchCapabilityPolicy(ResearchMode.BALANCED).limits.max_results_per_unit
# Room for other records of the starting work, which every arm must skip.
SPARE = 10

MIN_THIN_CASES = 50
MIN_THIN_PERCENT = 10
MIN_GAIN_POINTS = 5
MAX_P95_MS = 500
PARALLEL = 4
TIMED = 200
WARM_UP = 8

# The atlas starts with the export on which all earlier questions were drawn.
EARLIER_WORKS = 603_095
_CODE = (
    scholar,
    scholar_index,
    scholar_multilingual,
    scholar_vectors,
    catalog_agent,
    local_corpus,
    policy,
    works,
    scidocs,
)
Log = Callable[[str], None]


class EvaluationError(ValueError):
    """A reason to stop. The message contains no path, title or ID."""


@dataclass(frozen=True)
class Case:
    """One starting work with the keys of the local works that it cites."""

    unit: ResearchUnit
    document_id: str
    key: str
    words: tuple[str, ...]
    field: str
    earlier: bool
    cited: frozenset[str]

    def is_start(self, paper: dict[str, Any]) -> bool:
        """Recognize the starting work, also under another record."""
        lead = _lead(self.unit, paper)
        return (
            paper["id"] == self.document_id
            or tuple(tokens(paper["title"])) == self.words
            or (lead is not None and lead.key == self.key)
        )


class _WithoutStart:
    """Answer the agent as if the catalog did not contain the starting work."""

    version = ""

    def __init__(self, index: Scholar, case: Case) -> None:
        self._index, self._case = index, case

    def current(self) -> _WithoutStart:
        return self

    def search(self, q: str, *, limit: int) -> dict[str, Any]:
        page = self._index.search(q, limit=limit + SPARE)
        items = [paper for paper in page["items"] if not self._case.is_start(paper)]
        return {"items": items[:limit]}


@dataclass(frozen=True)
class Outcome:
    """Work keys returned by each arm, best first."""

    case: Case
    agent: list[str]
    semantic: list[str]
    lexical: list[str]

    @property
    def thin(self) -> bool:
        """Tell whether the agent alone found too few works."""
        return len(self.agent) < THIN


def _lead(unit: ResearchUnit, paper: dict[str, Any]) -> Lead | None:
    return bibliographic_lead(
        unit,
        Origin.CATALOG,
        document_id=paper["id"],
        title=paper["title"],
        authors=paper["authors"],
        year=paper["year"],
        url=paper["url"],
        doi=paper["doi"],
    )


def code_sha256() -> str:
    """Identify the measured search code and this protocol."""
    found = hashlib.sha256()
    for path in (*(Path(str(module.__file__)) for module in _CODE), Path(__file__)):
        found.update(hashlib.sha256(path.read_bytes()).digest())
    return found.hexdigest()


def hint_targets() -> frozenset[str]:
    """Return the works that earlier title queries were made from."""
    with title_hints.RECORDING.open(encoding="utf-8", newline="") as stream:
        targets = frozenset(row["target"] for row in csv.DictReader(stream))
    if len(targets) != 780:
        raise EvaluationError("The recorded title hints have changed")
    return targets


def _paper(db: sqlite3.Connection, row: int) -> dict[str, Any]:
    found = db.execute("SELECT payload FROM papers WHERE rowid=?", (row,)).fetchone()
    return json.loads(found[0])


def _case(
    db: sqlite3.Connection, row: int, excluded: frozenset[str], rejected: Counter[str]
) -> Case | None:
    """Check one work against the rules that were fixed for all of them."""
    references = [
        dst
        for (dst,) in db.execute("SELECT dst FROM edges WHERE src=? ORDER BY dst", (row,))
        if dst != row
    ]
    if len(references) < MIN_CITED:
        rejected["too_few_local_citations"] += 1
        return None
    paper = _paper(db, row)
    if paper["id"] in excluded:
        rejected["title_hint_target"] += 1
        return None
    title = " ".join(paper["title"].split())
    query = " ".join(search_terms(title))
    if not 3 <= len(title) <= 500 or is_identifier(title) or not question_terms(query):
        rejected["unusable_title"] += 1
        return None
    unit = ResearchUnit(id="case", question=title, purpose="offline evaluation")
    lead = _lead(unit, paper)
    assert lead is not None  # Only an empty title has no lead.
    start = Case(
        unit=unit,
        document_id=paper["id"],
        key=lead.key,
        words=tuple(tokens(paper["title"])),
        field=paper["field"],
        earlier=row < EARLIER_WORKS,
        cited=frozenset(),
    )
    cited = set()
    for reference in references:
        other = _paper(db, reference)
        found = _lead(unit, other)
        if found is not None and not start.is_start(other):
            cited.add(found.key)
    if len(cited) < MIN_CITED:
        rejected["too_few_local_citations"] += 1
        return None
    return replace(start, cited=frozenset(cited))


def select(
    index: Scholar, excluded: frozenset[str], count: int = CASES
) -> tuple[list[Case], Counter[str]]:
    """Take the works with the lowest hashes, one field after the other."""
    size = len(index.meta)
    hashes = np.empty(size, np.uint64)
    with closing(index.connect()) as db:
        # Reads the compact index of IDs, not the table with all records.
        ids = db.execute("SELECT rowid, id FROM papers INDEXED BY sqlite_autoindex_papers_1")
        for row, key in ids:
            value = hashlib.sha256(f"{SEED}:{key}".encode()).digest()[:8]
            hashes[row] = int.from_bytes(value, "big")
        rejected: Counter[str] = Counter()
        chosen: list[Case] = []
        seen: set[str] = set()

        def of_field(code: int) -> Iterator[Case]:
            rows = np.flatnonzero(index.meta["field"] == code)
            for row in rows[np.argsort(hashes[rows], kind="stable")]:
                case = _case(db, int(row), excluded, rejected)
                if case is None:
                    continue
                if case.key in seen:
                    rejected["repeated_work"] += 1
                    continue
                seen.add(case.key)
                yield case

        remaining = [of_field(i) for i, name in enumerate(index.fields) if name]
        while remaining and len(chosen) < count:
            # The last round may not need every field.
            for cases in remaining[: count - len(chosen)]:
                case = next(cases, None)
                if case is None:
                    remaining.remove(cases)
                else:
                    chosen.append(case)
    return chosen, rejected


def agent_keys(index: Scholar, case: Case) -> list[str]:
    """Run the unchanged agent of the app on a catalog without the starting work."""
    agent = CatalogAgent(cast(ScholarCatalog, _WithoutStart(index, case)))
    result = asyncio.run(agent.search(case.unit, max_results=LIMIT))
    return [lead.key for lead in result.leads]


def extra_keys(
    index: Scholar, case: Case, method: Method, known: list[str]
) -> list[str]:
    """Return the next new works without the word filter of the agent."""
    question = case.unit.question
    if method != "semantic":
        question = " ".join(search_terms(question)[:16])
    page = index.search(question, limit=ADDED + THIN - 1 + SPARE, method=method)
    found: list[str] = []
    for paper in page["items"]:
        lead = _lead(case.unit, paper)
        if lead and not case.is_start(paper) and lead.key not in (*known, *found):
            found.append(lead.key)
    return found[:ADDED]


def run(index: Scholar, cases: list[Case], log: Log = lambda _: None) -> list[Outcome]:
    """Extend only thin results and never displace what the agent found."""
    outcomes = []
    started = time.monotonic()
    for done, case in enumerate(cases, 1):
        agent = agent_keys(index, case)
        semantic = lexical = agent
        if len(agent) < THIN:
            semantic = agent + extra_keys(index, case, "semantic", agent)
            lexical = agent + extra_keys(index, case, "lexical", agent)
        outcomes.append(Outcome(case, agent, semantic, lexical))
        if done % 50 == 0:
            rest = (time.monotonic() - started) / done * (len(cases) - done) / 60
            log(f"{done} of {len(cases)} works, about {rest:.0f} minutes left")
    return outcomes


def percentile(values: list[float], percent: int) -> float:
    """Return the nearest-rank percentile, which is always a measured value."""
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def measure_latency(index: Scholar, cases: list[Case]) -> dict[str, Any]:
    """Time the additional search with parallel requests after a short warm-up."""

    def timed(case: Case) -> float:
        start = time.perf_counter()
        extra_keys(index, case, "semantic", [])
        return (time.perf_counter() - start) * 1000

    timing, others = cases[:TIMED], cases[TIMED : TIMED + WARM_UP]
    with ThreadPoolExecutor(PARALLEL) as pool:
        list(pool.map(timed, others or timing[:WARM_UP]))
        times = list(pool.map(timed, timing))
    return {
        "requests": len(times),
        "parallel": PARALLEL,
        "median_ms": round(statistics.median(times), 1),
        "p95_ms": round(percentile(times, 95), 1),
        "max_ms": round(max(times), 1),
        "e5_copy_in_memory": any(
            index.neural is not None
            and shortlist.documents is index.neural.documents
            and shortlist._codes is not None
            for shortlist in index._shortlists
        ),
        "load_per_cpu": round(os.getloadavg()[0] / (os.cpu_count() or 1), 2),
    }


def _summary(outcomes: list[Outcome]) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for name in ("agent", "semantic", "lexical"):
        hits = [len(o.case.cited.intersection(getattr(o, name))) for o in outcomes]
        added = [getattr(o, name)[len(o.agent) :] for o in outcomes]
        arms[name] = {
            "works_with_a_cited_result": sum(hit > 0 for hit in hits),
            "added_results": sum(map(len, added)),
            "added_cited_results": sum(
                len(o.case.cited.intersection(new))
                for o, new in zip(outcomes, added, strict=True)
            ),
        }
    return {"works": len(outcomes), "arms": arms}


def _comparison(thin: list[Outcome], other: str) -> dict[str, Any]:
    def found(name: str) -> list[float]:
        return [float(not o.case.cited.isdisjoint(getattr(o, name))) for o in thin]

    change = scidocs.paired(found(other), found("semantic"))
    # Whole numbers, so that exactly five points are not lost to rounding.
    enough = 100 * (change["wins"] - change["losses"]) >= MIN_GAIN_POINTS * len(thin)
    return {**change, "met": enough and change["interval95"][0] > 0}


def report(outcomes: list[Outcome], latency: dict[str, Any]) -> dict[str, Any]:
    """Apply the fixed conditions and claim nothing on too few cases."""
    thin = [outcome for outcome in outcomes if outcome.thin]
    comparisons = (
        {f"semantic_minus_{name}": _comparison(thin, name) for name in ("agent", "lexical")}
        if thin
        else {}
    )
    conditions = {
        "enough_thin_works": 100 * len(thin) >= MIN_THIN_PERCENT * len(outcomes),
        "gain_over_agent_and_lexical": bool(thin)
        and all(comparison["met"] for comparison in comparisons.values()),
        "latency": latency["p95_ms"] <= MAX_P95_MS,
    }
    if len(outcomes) < CASES or len(thin) < MIN_THIN_CASES:
        verdict = "inconclusive"
    else:
        verdict = "met" if all(conditions.values()) else "not met"
    # Descriptive only. A long title makes the word filter of the agent stricter.
    lengths = {
        name: {"works": 0, "thin": 0} for name in ("up_to_6", "7_to_12", "over_12")
    }
    for outcome in outcomes:
        words = len(search_terms(outcome.case.unit.question))
        name = "up_to_6" if words <= 6 else "7_to_12" if words <= 12 else "over_12"
        lengths[name]["works"] += 1
        lengths[name]["thin"] += outcome.thin
    return {
        "all": _summary(outcomes),
        "thin": {
            **_summary(thin),
            "by_agent_results": {
                str(n): sum(len(o.agent) == n for o in thin) for n in range(THIN)
            },
        },
        "by_query_words": lengths,
        "comparisons_on_thin_works": comparisons,
        "latency": latency,
        "conditions": conditions,
        "verdict": verdict,
    }


def evaluate(data: Path, titles: int, log: Log = lambda _: None) -> dict[str, Any]:
    """Check all inputs, select the works, then measure speed and results."""
    code = code_sha256()
    excluded = hint_targets()
    path = corpus(data)
    version = generation(path)
    log("Opening the finished index")
    catalog = ScholarCatalog(data, prepared_only=True)
    index = catalog.current()
    if len(index.meta) != titles:
        raise EvaluationError(f"The index has {len(index.meta):,} works instead of {titles:,}")
    if index.neural is None:
        raise EvaluationError("The E5 title vectors or the local model are not ready")
    if index.vectors.documents is None or len(index.vectors.documents) != titles:
        raise EvaluationError("The SVD vectors are missing or incomplete")
    checksum = digest(path)
    index.warmed.wait()
    log("Selecting works")
    cases, rejected = select(index, excluded)
    if not cases:
        raise EvaluationError("No work meets the selection rules")
    log("Measuring the additional search")
    latency = measure_latency(index, cases)
    outcomes = run(index, cases, log)
    if code_sha256() != code or generation(path) != version or catalog.version != version:
        raise EvaluationError("The code or the catalog changed during the run. Start again")
    fields = Counter(case.field for case in cases)
    return {
        "protocol": PROTOCOL,
        "seed": SEED,
        "code_sha256": code,
        "catalog": {"works": titles, "sha256": checksum},
        "encoder": scholar_multilingual.VERSION,
        "sqlite": sqlite3.sqlite_version,
        "numpy": np.__version__,
        "selection": {
            "works": len(cases),
            "fields": len(fields),
            "fewest_and_most_per_field": [min(fields.values()), max(fields.values())],
            "outside_the_earlier_export": sum(not case.earlier for case in cases),
            "median_cited_works": statistics.median(len(case.cited) for case in cases),
            "rejected": dict(sorted(rejected.items())),
        },
        **report(outcomes, latency),
    }


def _log(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def main() -> None:
    """Print one JSON report without titles, work IDs or paths."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--titles", type=int, required=True, help="Expected works in the index")
    args = parser.parse_args()
    try:
        output = evaluate(args.data, args.titles, _log)
    except EvaluationError as error:
        parser.error(str(error))
    except (OSError, ValueError, KeyError, sqlite3.Error, ResearchFailure) as error:
        # The text of these errors can contain a path or a record.
        parser.error(f"The evaluation stopped: {type(error).__name__}")
    sys.stdout.write(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
