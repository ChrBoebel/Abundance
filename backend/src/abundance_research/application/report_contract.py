"""Bind the published report to admitted records and cap its confidence."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.measurements import measurement_cautions
from abundance_research.application.quantities import unit_issue
from abundance_research.application.wording import null_effect_note
from abundance_research.application.works import publication_id, title_key
from abundance_research.domain import (
    Claim,
    ClaimCaveat,
    ClaimVerdict,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    PublicationStatus,
    ResearchReport,
)

_NO_SUPPORT = "No admitted evidence directly supports this claim."


def _references(ids: list[str], records: dict[str, EvidenceRecord]) -> list[str]:
    return list(dict.fromkeys(ref for ref in ids if ref in records))


def _usable(record: EvidenceRecord) -> bool:
    # Only admission-time signals are available here. Search intent and
    # optional semantic assessments must never decide a claim's confidence.
    quality = record.assessment
    return Confidence.LOW not in (quality.credibility, quality.relevance)


def _has_corroboration(records: list[EvidenceRecord]) -> bool:
    # A primary document may be the only source for its own results. For
    # other records require a pair that passes every diversity test together.
    if any(
        record.assessment.is_primary
        and record.assessment.credibility is Confidence.HIGH
        for record in records
    ):
        return True
    fingerprints = [
        (
            r.source_host,
            evidence_content_sha256(r),
            publication_id(r.url),
            title_key(r.title, r.url),
        )
        for r in records
        # A report about a study repeats it and is no second result.
        if r.source_host and not r.secondary
    ]
    return any(
        host_a != host_b
        and text_a != text_b
        and (work_a is None or work_a != work_b)
        and (title_a is None or title_a != title_b)
        for (host_a, text_a, work_a, title_a), (
            host_b,
            text_b,
            work_b,
            title_b,
        ) in combinations(fingerprints, 2)
    )


def _bind_claim(
    claim: Claim, records: dict[str, EvidenceRecord], german: bool
) -> Claim:
    ids = _references(claim.evidence_ids, records)
    # The OpenRouter adapter may already have supplied the English default.
    notes = [
        note.strip()
        for note in claim.uncertainty_notes
        if note.strip() and note != _NO_SUPPORT
    ]
    counters: list[CounterEvidence] = []
    for counter in claim.counter_evidence:
        summary = counter.summary.strip()
        if not summary:
            continue
        refs = _references(counter.evidence_ids, records)
        if refs:
            counters.append(
                counter.model_copy(update={"summary": summary, "evidence_ids": refs})
            )
            if counter.narrows:
                notes.append(
                    "Ein Gegenbefund betrifft eine andere Gruppe, Umgebung oder Form der Maßnahme. "
                    "Er begrenzt die Übertragbarkeit und widerlegt die Aussage nicht."
                    if german
                    else "A counterfinding concerns another group, setting or form of the "
                    "intervention. It limits how far the claim transfers and does not refute it."
                )
            if conflict := unit_issue(summary, [records[ref].excerpt for ref in refs]):
                prefix = "Zum Gegenbeleg" if german else "On the counterevidence"
                notes.append(f"{prefix}: {conflict.explain(german=german)}")
        else:
            prefix = "Einwand ohne Quellenbeleg" if german else "Uncited objection"
            notes.append(f"{prefix} — {summary}")

    cited = [records[ref] for ref in ids]
    usable = [record for record in cited if _usable(record)]
    confidence = claim.confidence
    if not ids:
        confidence = Confidence.LOW
        notes.append(
            "Für diese Aussage fehlt ein Quellenbeleg." if german else _NO_SUPPORT
        )
    elif not usable:
        confidence = Confidence.LOW
        notes.append(
            "Alle zitierten Quellen haben eine geringe Relevanz oder Glaubwürdigkeit."
            if german
            else "All cited sources have low relevance or credibility."
        )
    elif confidence is Confidence.HIGH:
        if any(counter.impact is Confidence.HIGH for counter in counters):
            confidence = Confidence.MEDIUM
            notes.append(
                "Ein gewichtiger Gegenbeleg schränkt die Aussage ein."
                if german
                else "A material counterargument limits confidence in this claim."
            )
        elif not _has_corroboration(
            [record for record in usable if record.text_basis != "paraphrase"]
        ):
            confidence = Confidence.MEDIUM
            notes.append(
                "Eine belastbare Primärquelle oder eine weitere eigenständige Quelle fehlt."
                if german
                else "A credible primary source or distinct corroborating source is missing."
            )

    if any(record.text_basis == "paraphrase" for record in cited):
        notes.append(
            "Mindestens ein Beleg ist eine redaktionelle Paraphrase, kein Wortlaut der verlinkten Quelle."
            if german
            else "At least one citation is an editorial paraphrase, not the wording of the linked source."
        )

    if cited and all(record.secondary for record in cited):
        confidence = Confidence.LOW
        notes.append(
            "Beruht nur auf einem Bericht über Forschung. Die Originalarbeit wurde nicht ausgewertet."
            if german
            else "Rests only on a report about research. The original work was not evaluated."
        )
    opposing = [records[ref] for counter in counters for ref in counter.evidence_ids]
    if any(record.partial for record in [*cited, *opposing]):
        notes.append(
            "Von mindestens einer Quelle lag nur ein Abstract oder kurzer Text vor. "
            "Bedingungen und Einzelwerte können fehlen."
            if german
            else "Only an abstract or a short text of at least one source was available. "
            "Conditions and exact values may be missing."
        )

    noted = {record.notice.status for record in cited if record.notice}
    if PublicationStatus.RETRACTED in noted:
        # A sure retraction never gets this far.
        confidence = Confidence.LOW
        notes.append(
            "Für eine zitierte Quelle ist eine Rücknahme verzeichnet, deren Stand oder Zuordnung unklar ist."
            if german
            else "A retraction with an unclear state or match is on record for a cited source."
        )
    elif noted & {PublicationStatus.EXPRESSION_OF_CONCERN, PublicationStatus.UNCLEAR}:
        if confidence is Confidence.HIGH:
            confidence = Confidence.MEDIUM
        notes.append(
            "Zu einer zitierten Quelle ist ein Warnhinweis verzeichnet, siehe Quellen."
            if german
            else "A notice of concern is on record for a cited source, see sources."
        )

    caveat: ClaimCaveat | None = None
    if cited:
        cautions = measurement_cautions(
            claim.statement,
            [record.excerpt for record in cited],
            german=german,
            check_original=not any(record.assessment.is_primary for record in usable),
        )
        if note := null_effect_note(
            claim.statement,
            # Elsewhere, a long article may test another outcome for equivalence.
            [*claim.quotes.values()],
            german=german,
        ):
            cautions = [*cautions, note]
            caveat = ClaimCaveat.EQUIVALENCE_TEST
        notes.extend(cautions)
        if conflict := unit_issue(claim.statement, [record.excerpt for record in cited]):
            confidence = Confidence.LOW
            notes.append(conflict.explain(german=german))
        # A concrete measurement warning conflicts with an unqualified high
        # rating. This is independent of the semantic verifier.
        if cautions and confidence is Confidence.HIGH:
            confidence = Confidence.MEDIUM

    return claim.model_copy(
        update={
            "evidence_ids": ids,
            "counter_evidence": counters,
            "confidence": confidence,
            "uncertainty_notes": list(dict.fromkeys(notes)),
            # Never keep a value from elsewhere.
            "caveat": caveat,
        }
    )


def enforce_report_contract(
    report: ResearchReport,
    *,
    inquiry_id: str,
    evidence: Sequence[EvidenceRecord],
    language: str = "en",
) -> ResearchReport:
    """Bind references and cap confidence without ever promoting a draft."""
    german = language.casefold().split("-")[0] == "de"
    records = {record.id: record for record in evidence}
    claims = [
        _bind_claim(claim, records, german)
        for claim in report.claims
        if claim.statement.strip()
    ]
    # Claims that failed verification stay visible but carry no conclusion.
    confirmed = [claim for claim in claims if claim.verdict in {None, ClaimVerdict.SUPPORTS}]
    # A mixed report can remain useful, but high confidence requires all its
    # individual claims to qualify. An empty or entirely weak report stays low.
    confidence = report.confidence
    if all(claim.confidence is Confidence.LOW for claim in confirmed):
        confidence = Confidence.LOW
    elif confidence is Confidence.HIGH and any(
        c.confidence is not Confidence.HIGH for c in confirmed
    ):
        confidence = Confidence.MEDIUM

    summary = report.summary
    if not any(_usable(records[ref]) for claim in confirmed for ref in claim.evidence_ids):
        unchecked = bool(claims) and all(
            claim.verdict is ClaimVerdict.NOT_CHECKED for claim in claims
        )
        summary = (
            (
                "Die Aussagen sind mit Quellen verknüpft, wurden aber nicht gegengeprüft. "
                "Die Frage bleibt offen."
                if german
                else "The claims link to sources but were not verified. The question remains open."
            )
            if unchecked
            else "Für die Kernaussagen fehlen belastbare Quellenbelege. Die Frage bleibt offen."
            if german
            else "The findings lack reliable supporting citations. The question remains open."
        )
    return report.model_copy(
        update={
            "inquiry_id": inquiry_id,
            "claims": claims,
            "evidence": list(evidence),
            "summary": summary,
            "confidence": confidence,
            "markdown": "",
        }
    )
