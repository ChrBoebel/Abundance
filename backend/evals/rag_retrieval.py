"""Compare lexical and combined retrieval with titles or German questions.

This diagnostic asks whether a query leads back to the abstract it came from.
It does not measure how well the search answers questions. The output contains
only counts and versions, never queries, passages, document ids or paths.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.application.errors import ResearchFailure

CORPUS = Path(__file__).resolve().parents[1] / "data/rag/abstracts.jsonl"
PER_FIELD = 10
LIMIT = 5
PROTOCOL = "title-to-abstract-v1"
QUESTION_PROTOCOL = "german-question-to-abstract-v1"

Case = tuple[str, str, str]  # Field, document id and query.


class MissingVectorsError(RuntimeError):
    """The requested comparison has no usable vectors for this corpus."""


class QuestionFileError(ValueError):
    """The questions do not fit the fixed selection for this corpus."""


def select(documents: Iterable[dict[str, Any]]) -> list[Case]:
    """Take the works with the smallest SHA-256 of their id in every field."""
    fields: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for row in documents:
        key = sha256(row["id"].encode()).hexdigest()
        fields[row["field"] or "Unassigned"].append((key, row["id"], row["title"]))
    return [
        (field, document_id, title)
        for field in sorted(fields)
        for _, document_id, title in sorted(fields[field])[:PER_FIELD]
    ]


def load_questions(path: Path, selected: Sequence[Case]) -> tuple[list[Case], str]:
    """Require one question for the first selected work of every field."""
    try:
        content = path.read_bytes()
        rows = json.loads(content)
    except (OSError, ValueError, RecursionError) as exc:
        raise QuestionFileError(
            "The question file is missing or is not valid JSON."
        ) from exc
    if not isinstance(rows, list):
        raise QuestionFileError("The question file must contain a list.")
    cases: list[Case] = []
    for number, row in enumerate(rows, start=1):
        if (
            not isinstance(row, dict)
            or set(row) != {"field", "id", "question"}
            or not all(
                isinstance(value, str) and value.strip() for value in row.values()
            )
        ):
            raise QuestionFileError(
                f"Question {number} needs a field, an id and a text."
            )
        cases.append((row["field"], row["id"], row["question"]))
    first: dict[str, str] = {}
    for field, document_id, _ in selected:
        first.setdefault(field, document_id)
    if sorted(case[:2] for case in cases) != sorted(first.items()):
        raise QuestionFileError(
            "Questions must match the first selected work of each field once."
        )
    return sorted(cases), sha256(content).hexdigest()


def measure(
    source: LocalCorpusEvidenceSource, cases: Sequence[Case]
) -> dict[str, dict[str, int]]:
    """Count own abstracts, other results and empty results per field and overall."""
    counts: dict[str, dict[str, int]] = {}
    for field, document_id, query in cases:
        # The id is compared only after retrieval and never reaches the search.
        ids = [hit.document_id for hit in source.retrieve(query, limit=LIMIT)]
        outcome = {
            "hit@1": ids[:1] == [document_id],
            f"hit@{LIMIT}": document_id in ids,
            "other_only": bool(ids) and document_id not in ids,
            "empty": not ids,
        }
        for group in (field, "overall"):
            total = counts.setdefault(group, dict.fromkeys(outcome, 0))
            for name, value in outcome.items():
                total[name] += value
    return counts


def compare(
    source: LocalCorpusEvidenceSource, questions: Path | None = None
) -> dict[str, Any]:
    """Run the same queries through one index with and without its vectors."""
    with source._lock:
        source._index()
        cases = select(source._documents())
    protocol, per_field = PROTOCOL, PER_FIELD
    versions: dict[str, str] = {}
    if questions is not None:
        cases, versions["questions"] = load_questions(questions, cases)
        protocol, per_field = QUESTION_PROTOCOL, 1
    vectors = source._vectors
    if vectors is None:
        raise MissingVectorsError(
            "No usable passage vectors for this corpus. Build them first."
        )
    try:
        source._vectors = None
        lexical = measure(source, cases)
        source._vectors = vectors
        combined = measure(source, cases)
        # The adapter drops its vectors when a query cannot be encoded.
        if source._vectors is None:
            raise MissingVectorsError("Encoding failed during the combined run.")
    finally:
        source._vectors = vectors

    def group(name: str) -> dict[str, Any]:
        queries = sum(name in (field, "overall") for field, _, _ in cases)
        return {
            "queries": queries,
            "lexical": lexical[name],
            "combined": combined[name],
        }

    versions |= {item.name: item.version for item in source.observability_artifacts("")}
    return {
        "protocol": protocol,
        "per_field": per_field,
        "versions": versions,
        "overall": group("overall"),
        "fields": {
            field: group(field) for field in sorted({case[0] for case in cases})
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Print the aggregate comparison for one corpus as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, nargs="?", default=CORPUS)
    parser.add_argument(
        "--questions", type=Path, help="JSON file that replaces the titles"
    )
    args = parser.parse_args(argv)
    try:
        report = compare(LocalCorpusEvidenceSource(args.corpus), args.questions)
    except (MissingVectorsError, QuestionFileError, ResearchFailure) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
