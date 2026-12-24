"""Export recorded local answers with their exact passages as JSON.

The four questions were fixed before the recording. Run with
`python -m evals.recorded_answers > answers.json` while the local model is up.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from evals.rag_demo import (
    CORPUS,
    QUESTIONS,
    TOP,
    Answer,
    GenerationError,
    Hit,
    Retrieve,
    Span,
    answer,
    complete,
)

SELECTED = (0, 1, 10, 18)
# These labels describe the setup. The export cannot verify the loaded weights.
MODEL_LABEL = "Qwen3 1.7B · Q8_0"
CORPUS_LABEL = "16 deutschsprachige Studiennotizen"
DOCS = "https://github.com/ChrBoebel/Abundance/blob/main/docs/rag-demo.md"


def _note(result: Answer, hits: Sequence[Hit]) -> str | None:
    """Explain a missing answer or discarded claims without showing their text."""
    if not hits:
        return "Kein passender Beleg im Korpus. Das Modell wurde nicht aufgerufen."
    if result.abstained:
        return "Das Modell hält die Frage mit den gefundenen Belegen für nicht beantwortbar."
    if result.rejected:
        reasons = ", ".join(dict.fromkeys(result.rejected))
        total = len(result.statements) + len(result.rejected)
        return f"{len(result.rejected)} von {total} Aussagen verworfen ({reasons})."
    return None


def record_case(question: str, hits: Sequence[Hit], result: Answer) -> dict[str, Any]:
    """Keep accepted claims and only the passages that they selected."""

    def key(span: Span) -> str:
        return f"{hits[span.source].document_id}:{span.start}-{span.end}"

    spans = {key(span): span for item in result.statements for span in item.spans}
    case: dict[str, Any] = {
        "question": question,
        "sentences": [
            {"text": item.text, "passages": [key(span) for span in item.spans]}
            for item in result.statements
        ],
        "passages": [
            {
                "id": name,
                "title": hits[span.source].title,
                "url": hits[span.source].url,
                # Offsets count from zero and exclude the end, as in text[start:end].
                "label": f"Studiennotiz · {hits[span.source].document_id} · "
                f"Zeichen {span.start}–{span.end}",
                "text": span.text,
            }
            for name, span in spans.items()
        ],
    }
    if note := _note(result, hits):
        case["note"] = note
    return case


def record(
    questions: Sequence[str],
    retrieve: Retrieve,
    call: Callable[[dict[str, Any]], str] = complete,
) -> dict[str, Any]:
    """Answer every question once with the unchanged demo logic."""
    cases = []
    for question in questions:
        hits = retrieve(question)
        cases.append(record_case(question, hits, answer(question, hits, call)))
    return {
        "recordedAt": date.today().isoformat(),
        "model": MODEL_LABEL,
        "corpus": CORPUS_LABEL,
        "docs": DOCS,
        "cases": cases,
    }


def main() -> int:
    """Write the complete export or nothing when one case fails."""
    from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
    from abundance_research.application.errors import ResearchFailure

    try:
        source = LocalCorpusEvidenceSource(CORPUS)
        items = json.loads(QUESTIONS.read_text("utf-8"))
        report = record(
            [items[index]["question"] for index in SELECTED],
            lambda question: source.retrieve(question, limit=TOP),
        )
    except (GenerationError, ResearchFailure) as exc:
        sys.stderr.write(f"Fehler: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
