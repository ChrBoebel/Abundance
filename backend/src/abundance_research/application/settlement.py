"""Bind findings and claims to sources and turn pair verdicts into a publishable result."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from abundance_research.application.claim_verification import (
    ClaimOutcome,
    claim_outcomes,
)
from abundance_research.application.evidence_assessment import bind_exact_quote
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerdict,
    ClaimVerificationVerdict,
    Confidence,
    CounterEvidence,
    EvidenceAssessment,
    EvidenceRecord,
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


def mark_secondary(
    evidence: Sequence[EvidenceRecord], assessments: Sequence[EvidenceAssessment]
) -> list[EvidenceRecord]:
    """Mark reports about research by others, as judged by the reader.

    Our own notes are excluded. They link to the original and carry `text_basis`.
    """
    judged = {
        item.evidence_id: not item.is_primary
        and item.source_kind in {SourceKind.NEWS, SourceKind.SECONDARY}
        for item in assessments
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
    """Remove unknown sources, foreign quotes and claims without any source."""
    records = {record.id: record for record in evidence}
    bound: dict[str, Claim] = {}
    for claim in claims:
        ids, quotes = _bind_references(claim.evidence_ids, claim.quotes, records)
        if not ids or not claim.statement.strip() or not claim.id.strip() or claim.id in bound:
            continue
        counters: list[CounterEvidence] = []
        for counter in claim.counter_evidence:
            refs, passages = _bind_references(counter.evidence_ids, counter.quotes, records)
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


def counter_claims(claims: Sequence[Claim], room: int) -> list[Claim]:
    """Present counterevidence to the verifier as claims, within the pair budget."""
    return [
        Claim(
            id=_counter_id(claim, index),
            statement=counter.summary,
            evidence_ids=counter.evidence_ids[:1],
            quotes=counter.quotes,
        )
        for claim in claims
        for index, counter in enumerate(claim.counter_evidence)
    ][: max(0, room)]


def _settle_objections(
    claim: Claim, outcomes: Mapping[str, ClaimOutcome]
) -> list[CounterEvidence]:
    """Drop refuted objections and mark those that nobody checked.

    An objection without an answer must not vanish. The report would then look
    as if the search had found no counterevidence.
    """
    settled = []
    for index, counter in enumerate(claim.counter_evidence):
        outcome = outcomes.get(_counter_id(claim, index))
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
                    "counter_evidence": _settle_objections(claim, outcomes),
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
                cited_count=sum(record.id in cited for record in works),
                used_count=sum(record.id in used for record in works),
            )
        )
    return summaries
