"""Compare the questions of a run with its findings before and after the editor.

Everything here is arithmetic on labels that the reader assigned. A missing
answer can thus be traced to the search, the reading or the wording, and a
finding that the editor left out can still be published in the reader's words.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import zip_longest

from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.quantities import states_value, unit_issue
from abundance_research.application.works import near_titles
from abundance_research.domain import (
    Claim,
    CounterEvidence,
    EvidenceRecord,
    EvidenceRelation,
    Finding,
    FindingKind,
    ResearchFacet,
    WorkReading,
)

_MAX_ADDED = 2
_MAX_POINTS = 5
# Papers name their limits under such words. This only ranks passages.
_LIMIT_TERMS = (
    "limitations of this study, generalizability to other samples, settings and countries",
    "Einschränkungen der Studie, Übertragbarkeit auf andere Gruppen und Länder",
)


def is_first_hand(finding: Finding, record: EvidenceRecord) -> bool:
    """Tell whether the source reports its own work and not that of others."""
    return not record.secondary and finding.own is not False


def _answers(finding: Finding, record: EvidenceRecord) -> bool:
    return (
        finding.kind is FindingKind.RESULT
        and not finding.subgroup
        and is_first_hand(finding, record)
    )


def original_titles(evidence: Sequence[EvidenceRecord]) -> list[str]:
    """Return the titles of studies that were read themselves."""
    return [record.title for record in evidence if record.secondary is False and record.read]


def withhold_second_hand(
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
) -> list[Finding]:
    """Leave out reports on others where the originals answer the same question.

    A report can round, mix up groups or misquote a title. It stays available for
    limits, for questions without a first-hand answer and for counterevidence,
    where every study counts on its own.
    """
    records = {record.id: record for record in evidence}
    open_ended = {f.question for f in facets if f.relation is EvidenceRelation.CHALLENGES}
    answered = {
        (finding.question, finding.kind)
        for finding in findings
        if finding.question
        and not finding.subgroup
        and is_first_hand(finding, records[finding.evidence_id])
    }
    titles = original_titles(evidence)

    def keep(finding: Finding) -> bool:
        if is_first_hand(finding, records[finding.evidence_id]):
            return True
        if finding.kind is FindingKind.IDENTITY and near_titles(finding.statement, titles):
            return False
        return (
            finding.kind is FindingKind.LIMIT
            or finding.question in open_ended
            or (finding.question, finding.kind) not in answered
        )

    return [finding for finding in findings if keep(finding)]


def unanswered(
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
) -> list[str]:
    """Return the questions without any first-hand result on the whole sample."""
    records = {record.id: record for record in evidence}
    answered = {f.question for f in findings if _answers(f, records[f.evidence_id])}
    return [facet.question for facet in facets if facet.question not in answered]


@dataclass(frozen=True, slots=True)
class OpenPoint:
    """What the first reading of a work left open."""

    # What the reader is asked for.
    note: str
    # Text that ranks the passages of the full document.
    search: tuple[str, ...]
    # The finding that a more exact one replaces, if there is one.
    finding_id: str = ""


def _is_exact(finding: Finding, passage: str) -> bool:
    return states_value(finding.statement) and unit_issue(finding.statement, [passage]) is None


def open_points(
    record: EvidenceRecord,
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
    queries: Mapping[str, Sequence[str]],
) -> list[OpenPoint]:
    """Name what this original should be able to answer but was not read for.

    `queries` holds the search texts by facet ID, in the language of the sources.
    """
    own = [f for f in findings if f.evidence_id == record.id and is_first_hand(f, record)]
    if not own:
        return []
    expected = next((f for f in own if f.kind is FindingKind.EXPECTATION), None)
    points = []
    if expected and not any(_answers(f, record) for f in own):
        points.append(
            OpenPoint(
                "The outcome that the study measured for the whole sample, with the value of every "
                f"group and its unit. Only this expectation is known so far: {expected.statement}",
                (expected.quote,),
            )
        )
    points += [
        OpenPoint(
            "The value of every group with its unit, or the exact cut-off with its own figures, "
            f"for this statement: {finding.statement}",
            (finding.quote,),
            finding.id,
        )
        for finding in own
        if finding.kind is FindingKind.RESULT and not _is_exact(finding, record.excerpt)
    ]
    points = points[: _MAX_POINTS - 2]
    limits = [f for f in own if f.kind is FindingKind.LIMIT]
    limited = {finding.question for finding in limits}
    missing = set(unanswered(findings, evidence, facets)) - limited
    points += [
        OpenPoint(
            f"The result for the whole sample on this question: {facet.question}",
            (facet.question, *queries.get(facet.id, ())),
        )
        for facet in facets
        if facet.relation is not EvidenceRelation.CHALLENGES and facet.question in missing
    ][: _MAX_POINTS - 1 - len(points)]
    if not limits:
        points.append(
            OpenPoint(
                "What the sample, setting, duration or design of this study leaves open for "
                "other groups or places.",
                _LIMIT_TERMS,
            )
        )
    return points


def work_to_reread(
    texts: Mapping[str, str],
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
    queries: Mapping[str, Sequence[str]],
) -> tuple[EvidenceRecord, list[OpenPoint]] | None:
    """Choose the original with a question that only it can answer, else the central one.

    A study of which only forecasts or metadata are known would otherwise lose its
    side of a comparison to the study that is already well covered.
    """
    asked = {f.question for f in facets if f.relation is not EvidenceRelation.CHALLENGES}

    missing = set(unanswered(findings, evidence, facets)) & asked
    missing -= {f.question for f in findings if f.kind is FindingKind.LIMIT}

    def weight(record: EvidenceRecord) -> tuple[int, int, int]:
        own = [f for f in findings if f.evidence_id == record.id and is_first_hand(f, record)]
        answers = [f for f in own if f.question in asked]
        unmeasured = any(f.kind is FindingKind.EXPECTATION for f in own) and not any(
            _answers(f, record) for f in own
        )
        return (
            len({f.question for f in answers} & missing) + unmeasured,
            sum(f.kind is FindingKind.RESULT for f in answers),
            len(answers),
        )

    candidates = [record for record in evidence if record.id in texts and weight(record)[2]]
    if not candidates:
        return None
    central = max(candidates, key=weight)
    points = open_points(central, findings, evidence, facets, queries)
    return (central, points) if points else None


def merge_readings(
    first: WorkReading, second: WorkReading, points: Sequence[OpenPoint], record: EvidenceRecord
) -> WorkReading:
    """Add a second reading and drop what it states more exactly.

    A vague finding only gives way to an exact one on the same part of the sample.
    The classification of the source stays that of the first reading.
    """
    before = {finding.id: finding for finding in first.findings}
    replaced: set[str] = set()
    added: list[Finding] = []
    for finding in second.findings:
        point = points[finding.settles - 1] if 0 < finding.settles <= len(points) else None
        old = before.get(point.finding_id) if point else None
        exact = _is_exact(finding, record.excerpt)
        if old and exact and finding.own is not False and finding.subgroup == old.subgroup:
            replaced.add(old.id)
            finding = finding.model_copy(update={"question": finding.question or old.question})
        elif old or any(
            finding.quote == f.quote and _numbers(finding.statement) <= _numbers(f.statement)
            for f in first.findings
        ):
            # It repeats what is known or still leaves the same point open.
            continue
        added.append(finding)
    kept = [finding for finding in first.findings if finding.id not in replaced]
    return first.model_copy(
        update={
            "assessment": first.assessment.model_copy(
                update={"content_sha256": evidence_content_sha256(record)}
            ),
            "findings": [*kept, *added],
            "dropped": dict(Counter(first.dropped) + Counter(second.dropped)),
            "weakened": first.weakened + second.weakened,
        }
    )


def describe_coverage(
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
    planned: int,
) -> list[dict[str, int]]:
    """Count what the editor receives for each question. It contains no text.

    The first `planned` questions belong to round one, the others to the follow-up.
    """
    records = {record.id: record for record in evidence}
    coverage = []
    for index, facet in enumerate(facets, start=1):
        rows = [(f, records[f.evidence_id]) for f in findings if f.question == facet.question]
        results = [(f, r) for f, r in rows if f.kind is FindingKind.RESULT]
        coverage.append(
            {
                "facet": index,
                "round": 1 if index <= planned else 2,
                "challenge": int(facet.relation is EvidenceRelation.CHALLENGES),
                "works": len({r.id for _, r in rows}),
                "findings": len(rows),
                "own_results": sum(_answers(f, r) for f, r in results),
                "subgroup_results": sum(f.subgroup and is_first_hand(f, r) for f, r in results),
                "reported_results": sum(not is_first_hand(f, r) for f, r in results),
                "limits": sum(f.kind is FindingKind.LIMIT for f, _ in rows),
                "unit_issues": sum(
                    unit_issue(f.statement, [r.excerpt]) is not None for f, r in rows
                ),
            }
        )
    return coverage


def count_dropped(readings: Sequence[WorkReading]) -> dict[str, int]:
    """Add up the findings that could not be bound to their source, by reason."""
    total: Counter[str] = Counter()
    for reading in readings:
        total.update(reading.dropped)
    return dict(sorted(total.items()))


def _numbers(text: str) -> set[str]:
    return {match.replace(",", ".") for match in re.findall(r"\d+(?:[.,]\d+)?", text)}


def _states(claim: Claim, finding: Finding) -> bool:
    """Tell whether a claim already gives this finding, in whatever words."""
    quote = claim.quotes.get(finding.evidence_id)
    if quote is None:
        return False
    numbers = _numbers(finding.statement)
    return (
        quote in finding.quote
        or finding.quote in quote
        or bool(numbers and numbers <= _numbers(claim.statement))
    )


def _is_challenge(
    claim: Claim, findings: Sequence[Finding], facets: Sequence[ResearchFacet]
) -> bool:
    """Tell whether a claim only answers questions that look for counterevidence."""
    relations = {facet.question: facet.relation for facet in facets}
    asked = {
        relations.get(finding.question)
        for finding in findings
        if claim.quotes.get(finding.evidence_id) == finding.quote
    }
    return asked == {EvidenceRelation.CHALLENGES}


def place_objections(
    claims: Sequence[Claim], findings: Sequence[Finding], facets: Sequence[ResearchFacet]
) -> list[Claim]:
    """Keep each objection once, at a claim that answers the inquiry itself.

    A claim from the search for counterevidence is an objection already. Two
    studies that differ would otherwise object to each other in both places.
    """
    placed: list[Claim] = []
    opposed: set[tuple[str, str]] = set()
    for claim in claims:
        own = set(claim.evidence_ids)
        chosen: dict[str, CounterEvidence] = {}
        if not _is_challenge(claim, findings, facets):
            # An opposite result says more than one about another setting.
            for counter in sorted(claim.counter_evidence, key=lambda item: item.narrows):
                ref = next(iter(counter.evidence_ids), "")
                if ref in chosen or any((ref, mine) in opposed for mine in own):
                    continue
                chosen[ref] = _reuse_claim(counter, ref, claims)
        opposed |= {(mine, ref) for mine in own for ref in chosen}
        placed.append(claim.model_copy(update={"counter_evidence": list(chosen.values())}))
    return placed


def _reuse_claim(counter: CounterEvidence, ref: str, claims: Sequence[Claim]) -> CounterEvidence:
    """Word an objection like the claim about the same finding, so that one check covers both."""
    finding = Finding(evidence_id=ref, statement=counter.summary, quote=counter.quotes.get(ref, "-"))
    same = next((claim for claim in claims if _states(claim, finding)), None)
    if same is None:
        return counter
    return counter.model_copy(
        update={
            "summary": same.statement,
            "evidence_ids": [ref],
            "quotes": {ref: same.quotes[ref]},
        }
    )


def complete_claims(
    claims: Sequence[Claim],
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
    max_claims: int,
) -> list[Claim]:
    """Add the reader's own sentence where the editor left a question unanswered.

    It costs no model call and passes the same verification as every other claim.
    Without any claim, the editor found nothing on the inquiry, and that stands.
    """
    kept = list(claims[:max_claims])
    if not kept:
        return kept
    records = {record.id: record for record in evidence}
    main = [claim for claim in kept if not _is_challenge(claim, findings, facets)]
    limits = [
        f
        for f in findings
        if f.kind is FindingKind.LIMIT and is_first_hand(f, records[f.evidence_id])
    ]
    groups = []
    for facet in facets:
        if facet.relation is not EvidenceRelation.CHALLENGES:
            own = [f for f in findings if f.question == facet.question]
            results = [f for f in own if _answers(f, records[f.evidence_id])]
            # A question about transfer is often answered by limits alone.
            groups.append(results or [f for f in limits if f in own])
    if not any(claim.counter_evidence for claim in main):
        # Without an objection, the report should at least say how far it reaches.
        groups.append(limits)
    central = {ref for claim in main for ref in claim.evidence_ids}
    for ref in dict.fromkeys(ref for claim in kept for ref in claim.evidence_ids):
        # Forecasts or metadata of a study are no answer without what it measured.
        if all(_tells_no_result(claim, findings) for claim in kept if ref in claim.evidence_ids):
            groups.append([f for f in findings if f.evidence_id == ref and _answers(f, records[ref])])

    def covered(group: Iterable[Finding], among: Sequence[Claim]) -> bool:
        return any(_states(claim, finding) for finding in group for claim in among)

    added = 0
    for position, group in enumerate(groups):
        if not group or covered(group, kept) or added == _MAX_ADDED:
            continue
        if len(kept) >= max_claims:
            spare = _spare(
                kept, [g for g in groups if covered(g, kept)], records, covered, findings
            )
            if spare is None:
                continue
            kept.remove(spare)
        best = min(
            group,
            key=lambda f: (
                unit_issue(f.statement, [records[f.evidence_id].excerpt]) is not None,
                f.kind is FindingKind.RESULT and not states_value(f.statement),
                # The limits of the study behind the answer matter most.
                f.evidence_id not in central,
            ),
        )
        claim = Claim(
            statement=best.statement,
            evidence_ids=[best.evidence_id],
            quotes={best.evidence_id: best.quote},
        )
        kept.insert(min(position, len(kept)), claim)
        added += 1
    return kept


def _tells_no_result(claim: Claim, findings: Sequence[Finding]) -> bool:
    """Tell whether a claim only holds forecasts, methods or bibliographic facts."""
    kinds = {f.kind for f in findings if claim.quotes.get(f.evidence_id) == f.quote}
    return bool(kinds) and not kinds & {FindingKind.RESULT, FindingKind.LIMIT}


def _spare(
    claims: Sequence[Claim],
    groups: Sequence[Sequence[Finding]],
    records: Mapping[str, EvidenceRecord],
    covered: Callable[[Iterable[Finding], Sequence[Claim]], bool],
    findings: Sequence[Finding],
) -> Claim | None:
    """Find a claim whose removal leaves every answered question answered."""
    spare = [
        claim
        for claim in reversed(claims)
        if not claim.counter_evidence
        and all(covered(group, [c for c in claims if c is not claim]) for group in groups)
    ]
    # Prefer to give up a claim that only rests on reports about others, then one that
    # tells no result at all.
    second_hand = [c for c in spare if all(records[ref].secondary for ref in c.evidence_ids)]
    aside = [claim for claim in spare if _tells_no_result(claim, findings)]
    return next(iter([*second_hand, *aside, *spare]), None)


def claims_from_findings(
    findings: Sequence[Finding],
    evidence: Sequence[EvidenceRecord],
    facets: Sequence[ResearchFacet],
    max_claims: int,
) -> list[Claim]:
    """Publish the reader's own sentences if the editing step gave no usable answer.

    Every question gets the measured results of the originals first, one per study in
    turn, then a limit. The sentences pass the same checks as any other claim.
    """
    records = {record.id: record for record in evidence}

    def usable(kind: FindingKind, question: str) -> list[Finding]:
        own = [
            f
            for f in findings
            if f.question == question and f.kind is kind and is_first_hand(f, records[f.evidence_id])
        ]
        own.sort(key=lambda f: (f.subgroup, not _is_exact(f, records[f.evidence_id].excerpt)))
        first = {f.evidence_id: f for f in reversed(own)}
        return [f for f in own if first[f.evidence_id] is f]

    ordered = sorted(facets, key=lambda facet: facet.relation is EvidenceRelation.CHALLENGES)
    results = [usable(FindingKind.RESULT, facet.question) for facet in ordered]
    limits = [usable(FindingKind.LIMIT, facet.question)[:1] for facet in ordered]
    turns = [f for turn in zip_longest(*results) for f in turn if f]
    chosen: list[Claim] = []
    # One place stays free for a limit, if there is one.
    room = max(1, max_claims - any(limits))
    for group, size in ((turns, room), ([f for g in limits for f in g], max_claims)):
        for finding in group:
            if len(chosen) < size and not any(_states(claim, finding) for claim in chosen):
                chosen.append(
                    Claim(
                        statement=finding.statement,
                        evidence_ids=[finding.evidence_id],
                        quotes={finding.evidence_id: finding.quote},
                    )
                )
    return chosen
