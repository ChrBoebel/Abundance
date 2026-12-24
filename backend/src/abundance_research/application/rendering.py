"""Deterministic Markdown rendering for structured research reports."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from abundance_research.application.report_contract import enforce_report_contract
from abundance_research.application.settlement import (
    cited_evidence_ids,
    used_evidence_ids,
)
from abundance_research.domain import (
    Claim,
    ClaimVerdict,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    ResearchReport,
)

_VERDICTS = {
    ClaimVerdict.INSUFFICIENT: ("Beleg reicht nicht aus", "Insufficient evidence"),
    ClaimVerdict.CONTRADICTS: ("Beleg widerspricht", "Contradicted by the source"),
    ClaimVerdict.UNVERIFIABLE: ("Nicht prüfbar", "Cannot be verified"),
    ClaimVerdict.NOT_CHECKED: ("Nicht geprüft", "Not checked"),
}


def _inline(value: str) -> str:
    """Keep generated values on one Markdown line and escape structural markers."""
    return re.sub(r"([\\`*_{}\[\]()<>#!|~])", r"\\\1", " ".join(value.split()))


def _citations(ids: list[str], source_numbers: dict[str, int]) -> str:
    numbers = sorted({source_numbers[item] for item in ids if item in source_numbers})
    return "".join(f"[{number}]" for number in numbers)


def _passage_label(record: EvidenceRecord, german: bool) -> str:
    """Locate a corpus passage without repeating its text."""
    if record.text_basis is None:
        return ""
    if german:
        kind = {"abstract": "Abstract", "paraphrase": "Paraphrase"}[record.text_basis]
        unit = "Zeichen"
    else:
        kind, unit = record.text_basis, "characters"
    document = _inline(str(record.metadata.get("document_id", "")))
    start, end = record.metadata.get("start"), record.metadata.get("end")
    return f" ({kind} {document}, {unit} {start}–{end})"


def render_report(report: ResearchReport, *, language: str = "en") -> str:
    """Render a bound report using only admitted evidence references."""
    german = language.casefold().split("-")[0] == "de"

    def confidence_line(level: Confidence) -> str:
        if german:
            value = {"low": "Niedrig", "medium": "Mittel", "high": "Hoch"}[level.value]
            return f"**Konfidenz:** {value}"
        return f"**Confidence:** {level.value}"

    source_numbers = {record.id: index for index, record in enumerate(report.evidence, start=1)}
    lines = [
        f"# {_inline(report.title)}",
        "",
        "## Kurzfassung" if german else "## Executive assessment",
        "",
        "\n\n".join(_inline(part) for part in re.split(r"\n\s*\n", report.summary.strip())),
        "",
        confidence_line(report.confidence),
        "",
        "## Kernaussagen und Belege" if german else "## Claim and evidence matrix",
        "",
    ]

    def verdict_label(verdict: ClaimVerdict) -> str:
        return _VERDICTS[verdict][0 if german else 1]

    def objection(counter: CounterEvidence) -> str:
        references = _citations(counter.evidence_ids, source_numbers)
        label = (
            f"**{verdict_label(counter.verdict)}:** " if counter.verdict in _VERDICTS else ""
        )
        return f"- {label}{_inline(counter.summary)} {references}".rstrip()

    def section(claim: Claim) -> None:
        citation_text = _citations(claim.evidence_ids, source_numbers)
        lines.extend(
            [
                f"### {_inline(claim.statement)} {citation_text}".rstrip(),
                "",
                confidence_line(claim.confidence),
            ]
        )
        if claim.counter_evidence:
            lines.extend(["", "**Gegenbelege:**" if german else "**Counterevidence:**"])
            lines.extend(objection(counter) for counter in claim.counter_evidence)
        if claim.uncertainty_notes:
            lines.extend(["", "**Einschränkungen:**" if german else "**Uncertainty:**"])
            lines.extend(f"- {_inline(note)}" for note in claim.uncertainty_notes)
        lines.append("")

    unconfirmed = [
        claim for claim in report.claims if claim.verdict not in {None, ClaimVerdict.SUPPORTS}
    ]
    for claim in report.claims:
        if claim not in unconfirmed:
            section(claim)
    if unconfirmed:
        lines.extend(
            [
                "## Nicht bestätigte Aussagen" if german else "## Unconfirmed claims",
                "",
                "Diese Aussagen tragen die Kurzfassung nicht."
                if german
                else "These claims do not support the assessment above.",
                "",
            ]
        )
        for claim in unconfirmed:
            assert claim.verdict is not None
            label = verdict_label(claim.verdict)
            citation_text = _citations(claim.evidence_ids, source_numbers)
            lines.append(f"- **{label}:** {_inline(claim.statement)} {citation_text}".rstrip())
            if claim.counter_evidence:
                lines.append("  - Gegenbelege:" if german else "  - Counterevidence:")
                lines.extend(f"    {objection(counter)}" for counter in claim.counter_evidence)
        lines.append("")

    lines.extend(["## Offene Fragen" if german else "## Limitations and open questions", ""])
    if report.open_questions:
        for item in report.open_questions:
            lines.append(f"- **{_inline(item.question)}** — {_inline(item.why_it_matters)}")
            if item.suggested_next_step:
                label = "Nächster Schritt" if german else "Next step"
                lines.append(f"  {label}: {_inline(item.suggested_next_step)}")
    else:
        lines.append(
            "Keine offenen Fragen erfasst." if german else "No material open question was recorded."
        )

    lines.extend(["", "## Quellen" if german else "## Sources", ""])
    cited = set(cited_evidence_ids(report.claims))
    entries = {
        record.id: f"[{number}] {_inline(record.title)}{_passage_label(record, german)}: {record.url}"
        for number, record in enumerate(report.evidence, start=1)
    }
    lines.extend(entry for ref, entry in entries.items() if ref in cited)
    failed = {record.id for record in report.evidence if record.read is False}
    listed = bool(cited & entries.keys())
    for heading, unused in (
        (
            "### Gelesen, nicht zitiert" if german else "### Read but not cited",
            [entry for ref, entry in entries.items() if ref not in cited | failed],
        ),
        (
            "### Gefunden, nicht ausgewertet" if german else "### Found but not evaluated",
            [entry for ref, entry in entries.items() if ref in failed - cited],
        ),
    ):
        if unused:
            lines.extend([*([""] if listed else []), heading, "", *unused])
            listed = True

    return "\n".join(lines).strip() + "\n"


def finalize_report(
    report: ResearchReport,
    *,
    inquiry_id: str | None = None,
    evidence: Sequence[EvidenceRecord] | None = None,
    language: str = "en",
) -> ResearchReport:
    """Bind the structured report and render Markdown from the same fields."""
    bound = enforce_report_contract(
        report,
        inquiry_id=inquiry_id if inquiry_id is not None else report.inquiry_id,
        evidence=evidence if evidence is not None else report.evidence,
        language=language,
    )
    return bound.model_copy(update={"markdown": render_report(bound, language=language)})


def _public_claim(claim: Claim) -> dict[str, Any]:
    """Drop private quotes, and the verdict if the claim was never verified."""
    payload = claim.model_dump(mode="json", exclude={"quotes", "verdict"})
    for counter in payload["counter_evidence"]:
        counter.pop("quotes", None)
        counter.pop("narrows", None)
        if counter["verdict"] is None:
            del counter["verdict"]
    return payload | ({"verdict": claim.verdict.value} if claim.verdict else {})


def public_report_payload(report: ResearchReport) -> dict[str, Any]:
    """Project a report for clients without raw excerpts or provider metadata."""
    cited = set(cited_evidence_ids(report.claims))
    used = set(used_evidence_ids(report.claims))
    return {
        "inquiry_id": report.inquiry_id,
        "title": report.title,
        "summary": report.summary,
        "confidence": report.confidence.value,
        "claims": [_public_claim(claim) for claim in report.claims],
        "evidence": [
            {
                "id": record.id,
                "title": record.title,
                "url": record.url,
                "relation": record.relation.value,
                "source_kind": record.assessment.source_kind.value,
                "is_primary": record.assessment.is_primary,
                "published_at": (
                    record.published_at.isoformat() if record.published_at else None
                ),
                **(
                    {"origins": [origin.value for origin in record.origins]}
                    if record.origins
                    else {}
                ),
                # Cited says that a claim links here, used that a check confirmed it.
                "cited": record.id in cited,
                "used": record.id in used,
                **({} if record.secondary is None else {"secondary": record.secondary}),
                **({} if record.read is None else {"read": record.read}),
                # A location in the corpus, never the passage itself.
                **(
                    {
                        "passage": {
                            "text_basis": record.text_basis,
                            **{key: record.metadata.get(key) for key in ("document_id", "start", "end")},
                        }
                    }
                    if record.text_basis
                    else {}
                ),
            }
            for record in report.evidence
        ],
        "open_questions": [item.model_dump(mode="json") for item in report.open_questions],
        "tracks": [track.model_dump(mode="json") for track in report.tracks],
        # This Markdown is rendered from the same public fields above. Keeping
        # it with the run lets history and capability shares reproduce the
        # exact report without retaining raw source excerpts.
        "markdown": report.markdown,
        "completed_at": report.completed_at.isoformat(),
    }
