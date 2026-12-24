"""Bind findings and claims to sources and turn pair verdicts into a publishable result."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from abundance_research.application.claim_verification import (
    ClaimOutcome,
    claim_outcomes,
)
from abundance_research.application.evidence_assessment import bind_exact_quote
from abundance_research.application.quantities import (
    MissingUnit,
    UnitConflict,
    unit_issue,
)
from abundance_research.application.wording import cites_a_work
from abundance_research.application.works import page_dois, publication_id, works_of
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerdict,
    ClaimVerificationVerdict,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    OpenQuestion,
    Origin,
    ResearchReport,
    ResearchUnit,
    SourceKind,
    TrackStatus,
    TrackSummary,
    WorkReading,
)


def bind_findings(record: EvidenceRecord, reading: WorkReading) -> WorkReading:
    """Drop findings that belong to another work or lack a verbatim passage."""
    return reading.model_copy(
        update={
            "findings": [
                finding
                for finding in reading.findings
                if finding.evidence_id == record.id
                and bind_exact_quote(record, finding.quote) is not None
            ]
        }
    )


def claim_unit_issue(
    statement: str, evidence_ids: Sequence[str], evidence: Sequence[EvidenceRecord]
) -> UnitConflict | MissingUnit | None:
    """Check a statement against its own values and those of its cited sources."""
    return unit_issue(
        statement, [record.excerpt for record in evidence if record.id in evidence_ids]
    )


def _is_about_a_work(record: EvidenceRecord | None) -> bool:
    """Recognize summaries and uploads whose own title cites the work they are about.

    Such a page can repeat a study so closely that a reader takes it for the study. A
    scholarly host or an identifier of its own speaks for a work, such as a replication.
    """
    return (
        record is not None
        and record.assessment.source_kind not in {SourceKind.ACADEMIC, SourceKind.PRIMARY}
        and publication_id(record.url) is None
        and not page_dois(record.url)
        and not record.metadata.get("doi")
        and cites_a_work(record.title)
    )


def mark_secondary(
    evidence: Sequence[EvidenceRecord], readings: Sequence[WorkReading]
) -> list[EvidenceRecord]:
    """Mark reports about research by others, as judged by the reader.

    Our own notes are excluded. They link to the original and carry `text_basis`.
    """
    records = {record.id: record for record in evidence}
    judged = {
        reading.assessment.evidence_id: _is_about_a_work(records.get(reading.assessment.evidence_id))
        or not reading.assessment.is_primary
        and (
            reading.secondary is True
            or reading.assessment.source_kind in {SourceKind.NEWS, SourceKind.SECONDARY}
        )
        for reading in readings
    }
    return [
        record.model_copy(update={"secondary": judged[record.id]})
        if record.id in judged and record.text_basis != "paraphrase"
        else record
        for record in evidence
    ]


def _bind_references(
    ids: Sequence[str], quotes: Mapping[str, str], records: Mapping[str, EvidenceRecord]
) -> tuple[list[str], dict[str, str]]:
    known = [ref for ref in dict.fromkeys(ids) if ref in records]
    return known, {
        ref: quote
        for ref in known
        if (quote := bind_exact_quote(records[ref], quotes.get(ref))) is not None
    }


def bind_claims(claims: Sequence[Claim], evidence: Sequence[EvidenceRecord]) -> list[Claim]:
    """Remove unknown sources, foreign quotes and claims without any source.

    Next to a study, a report about research is neither a second source nor
    counterevidence. Alone it may still carry a claim, which is then marked. Copies of
    one work neither confirm nor contradict each other.
    """
    works = works_of(evidence)
    records = {record.id: record for record in evidence}
    direct = {record.id for record in evidence if not record.secondary}
    bound: dict[str, Claim] = {}
    for claim in claims:
        ids, quotes = _bind_references(claim.evidence_ids, claim.quotes, records)
        if not ids or not claim.statement.strip() or not claim.id.strip() or claim.id in bound:
            continue
        rests_on_study = not direct.isdisjoint(ids)
        if rests_on_study:
            ids = [ref for ref in ids if ref in direct]
        first = {works[ref]: ref for ref in reversed(ids)}
        ids = [ref for ref in ids if first[works[ref]] == ref]
        quotes = {ref: quote for ref, quote in quotes.items() if ref in ids}
        cited = {works[ref] for ref in ids}
        counters: list[CounterEvidence] = []
        for counter in claim.counter_evidence:
            refs, passages = _bind_references(counter.evidence_ids, counter.quotes, records)
            # A work cannot object to its own result.
            refs = [
                ref
                for ref in refs
                if works[ref] not in cited and (ref in direct or not rests_on_study)
            ]
            passages = {ref: quote for ref, quote in passages.items() if ref in refs}
            if refs and counter.summary.strip():
                counters.append(
                    counter.model_copy(
                        update={"evidence_ids": refs, "quotes": passages, "verdict": None}
                    )
                )
        bound[claim.id] = claim.model_copy(
            update={
                "statement": claim.statement.strip(),
                "evidence_ids": ids,
                "quotes": quotes,
                "counter_evidence": counters,
                "verdict": None,
            }
        )
    return list(bound.values())


def _counter_id(claim: Claim, index: int) -> str:
    return f"{claim.id}/counter-{index}"


def _same_claim(counter: CounterEvidence, claims: Sequence[Claim]) -> Claim | None:
    """Find the claim that makes the same statement with the same source."""
    return next(
        (
            claim
            for claim in claims
            if claim.statement == counter.summary
            and set(counter.evidence_ids[:1]) & set(claim.evidence_ids)
        ),
        None,
    )


def counter_claims(claims: Sequence[Claim], room: int) -> list[Claim]:
    """Present counterevidence to the verifier as claims, within the pair budget.

    A sentence that is also a claim of its own is checked there and only once.
    """
    return [
        Claim(
            id=_counter_id(claim, index),
            statement=counter.summary,
            evidence_ids=counter.evidence_ids[:1],
            quotes=counter.quotes,
        )
        for claim in claims
        for index, counter in enumerate(claim.counter_evidence)
        if _same_claim(counter, claims) is None
    ][: max(0, room)]


def _settle_objections(
    claim: Claim, outcomes: Mapping[str, ClaimOutcome], claims: Sequence[Claim]
) -> list[CounterEvidence]:
    """Drop refuted objections and mark those that nobody checked.

    An objection without an answer must not vanish. The report would then look
    as if the search had found no counterevidence.
    """
    settled = []
    for index, counter in enumerate(claim.counter_evidence):
        shared = _same_claim(counter, claims)
        outcome = outcomes.get(shared.id if shared else _counter_id(claim, index))
        ref = next(iter(counter.evidence_ids), "")
        if shared and outcome and outcome.verdict and ref in outcome.unchecked_ids:
            # Another source confirmed that claim. This pair has no answer.
            outcome = None
        if shared and outcome and outcome.verdict and ref not in outcome.supporting_ids:
            continue
        if outcome is None or outcome.verdict is None:
            # A new wording of the claim does not undo an earlier check.
            verdict = counter.verdict or ClaimVerdict.NOT_CHECKED
        elif outcome.verdict is ClaimVerificationVerdict.SUPPORTS:
            verdict = ClaimVerdict.SUPPORTS
        else:
            continue
        settled.append(
            counter.model_copy(
                update={"verdict": verdict, "evidence_ids": counter.evidence_ids[:1]}
            )
        )
    return settled


def apply_verdicts(
    report: ResearchReport, rows: Sequence[ClaimEvidenceVerification]
) -> list[Claim]:
    """Set claim verdicts and keep only sources that carry a confirmed claim.

    A claim without a complete answer is `not_checked`. A source without an
    answer stays cited, so the published pair counts do not hide the missing check.
    """
    outcomes = claim_outcomes(report, rows)
    settled = []
    for claim in report.claims:
        outcome = outcomes[claim.id]
        verdict = (
            ClaimVerdict(outcome.verdict.value) if outcome.verdict else ClaimVerdict.NOT_CHECKED
        )
        confirmed = verdict is ClaimVerdict.SUPPORTS
        carrying = {*outcome.supporting_ids, *outcome.unchecked_ids}
        settled.append(
            claim.model_copy(
                update={
                    "verdict": verdict,
                    "evidence_ids": (
                        [ref for ref in claim.evidence_ids if ref in carrying]
                        if confirmed
                        else claim.evidence_ids
                    ),
                    "counter_evidence": _settle_objections(claim, outcomes, report.claims),
                    "confidence": claim.confidence if confirmed else Confidence.LOW,
                }
            )
        )
    return settled


# None stands for reports made without any verdicts.
_CONFIRMED = {None, ClaimVerdict.SUPPORTS}


def _references(claims: Sequence[Claim]) -> list[str]:
    return list(
        dict.fromkeys(
            ref
            for claim in claims
            for refs in (
                claim.evidence_ids,
                *(counter.evidence_ids for counter in claim.counter_evidence),
            )
            for ref in refs
        )
    )


def confirmed_only(claims: Sequence[Claim]) -> list[Claim]:
    """Return confirmed claims without objections that nobody checked."""
    return [
        claim.model_copy(
            update={
                "counter_evidence": [
                    counter for counter in claim.counter_evidence if counter.verdict in _CONFIRMED
                ]
            }
        )
        for claim in claims
        if claim.verdict in _CONFIRMED
    ]


def cited_evidence_ids(claims: Sequence[Claim]) -> list[str]:
    """Return every source that the report cites, whatever the verdict says."""
    return _references(claims)


def used_evidence_ids(claims: Sequence[Claim]) -> list[str]:
    """Return the sources behind confirmed claims and objections in citation order."""
    return _references(confirmed_only(claims))


def order_evidence(
    evidence: Sequence[EvidenceRecord], claims: Sequence[Claim]
) -> list[EvidenceRecord]:
    """Place confirmed sources first, then other cited ones, then those only read."""
    order = dict.fromkeys([*used_evidence_ids(claims), *cited_evidence_ids(claims)])
    rank = {ref: index for index, ref in enumerate(order)}
    return sorted(evidence, key=lambda record: rank.get(record.id, len(rank)))


def unedited_question(german: bool) -> OpenQuestion:
    """Say in the report that the editing step failed and what that means."""
    return OpenQuestion(
        question=(
            "Wie hängen die Einzelbefunde zusammen?" if german else "How do the single findings relate?"
        ),
        why_it_matters=(
            "Der Schritt, der die Befunde zusammenführt, ist ausgefallen. Die Aussagen sind einzelne "
            "Befunde aus den Quellen. Ein Abgleich mit Gegenbelegen fehlt."
            if german
            else "The step that brings the findings together failed. The claims are single "
            "findings of the sources. They were not compared with counterevidence."
        ),
    )


def unread_question(evidence: Sequence[EvidenceRecord], *, german: bool) -> list[OpenQuestion]:
    """Name the sources that were opened but could not be evaluated."""
    unread = [record.title for record in evidence if record.read is False]
    if not unread:
        return []
    count = f"{len(unread)} von {len(evidence)}" if german else f"{len(unread)} of {len(evidence)}"
    titles = "; ".join(title[:150] for title in unread[:3])
    if german:
        return [
            OpenQuestion(
                question="Was berichten die nicht ausgewerteten Quellen?",
                why_it_matters=f"{count} Quellen wurden gefunden, konnten aber nicht "
                f"ausgewertet werden: {titles}",
                suggested_next_step="Diese Quellen selbst lesen.",
            )
        ]
    return [
        OpenQuestion(
            question="What do the unevaluated sources report?",
            why_it_matters=f"{count} sources were found but could not be evaluated: {titles}",
            suggested_next_step="Read these sources directly.",
        )
    ]


def summarize_tracks(
    origins: Sequence[Origin],
    units: Sequence[ResearchUnit],
    results: Sequence[Mapping[str, Any]],
    evidence: Sequence[EvidenceRecord],
    claims: Sequence[Claim],
) -> list[TrackSummary]:
    """Account for every track, including one that failed or found nothing."""
    cited, used = cited_evidence_ids(claims), used_evidence_ids(claims)
    outcome = {row["unit_id"]: row for row in results}
    summaries = []
    for origin in origins:
        rows = [outcome[unit.id] for unit in units if unit.origin is origin and unit.id in outcome]
        hits = sum(
            len(row["result"]["evidence"]) + len(row["result"]["leads"])
            for row in rows
            if not row["failed"]
        )
        works = [record for record in evidence if origin in record.origins]
        summaries.append(
            TrackSummary(
                origin=origin,
                status=(
                    TrackStatus.UNAVAILABLE
                    if all(row["failed"] for row in rows)
                    else TrackStatus.OK
                    if hits
                    else TrackStatus.EMPTY
                ),
                query_count=len(rows),
                hit_count=hits,
                opened_count=len(works),
                read_count=sum(record.read is True for record in works),
                cited_count=sum(record.id in cited for record in works),
                used_count=sum(record.id in used for record in works),
            )
        )
    return summaries
