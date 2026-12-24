"""Deterministic boundaries for semantic claim verification."""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from abundance_research.application.errors import FailureCode
from abundance_research.application.evidence_assessment import (
    bind_exact_quote,
    evidence_content_sha256,
)
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationSummary,
    ClaimVerificationVerdict,
    Confidence,
    ResearchReport,
    VerificationStatus,
)

_TERM = re.compile(
    r"\d+(?:[.,]\d+)?(?:[ \t]*(?:%|percent\b|prozent\b))?|[^\W\d_]{4,}",
    re.IGNORECASE,
)
# Split before a capital letter or an opening mark, and at blank lines or list
# items. Initials and common abbreviations stay inside their sentence.
_SENTENCE_BREAK = re.compile(
    r"(?:(?<=[.!?…])|(?<=[.!?…][\"”“»)\]]))"
    r"(?<!\s\w\.)(?<!\.\w\.)(?<!\bal\.)(?<!\bca\.)(?<!\bvs\.)(?<!\bDr\.)(?<!\bNr\.)"
    r"\s+(?=[^\W\d_a-zß-öø-ÿ]|[\"“„«(\[])"
    r"|\s*\n\s*\n\s*"
    r"|\n(?=\s*(?:[-*•#|]|\d+[.)]\s))"
)


class PartialClaimVerifications(list[ClaimEvidenceVerification]):
    """Keep a known batch failure alongside usable rows, without the provider exception."""

    def __init__(
        self, rows: Sequence[ClaimEvidenceVerification], failure_code: FailureCode
    ) -> None:
        """Retain the sequence interface expected by existing verifiers and evaluators."""
        super().__init__(rows)
        self.failure_code = failure_code


def verification_quote(quote: str, excerpt: str) -> str | None:
    """Recover a verbatim span from the displayed passage, allowing only whitespace changes."""
    candidate = quote.strip()
    if not candidate:
        return None
    if candidate in excerpt:
        return candidate

    # Preserve token boundaries, case, punctuation, signs and units. Reject
    # ambiguous matches, including overlaps, and never truncate a quotation.
    words = candidate.split()
    if len(words) < 2:
        return None
    pattern = re.compile(r"(?<!\S)" + r"\s+".join(map(re.escape, words)) + r"(?!\S)")
    match = pattern.search(excerpt)
    if not match or len(match[0]) > 2000 or pattern.search(excerpt, match.start() + 1):
        return None
    return match[0]


def sentence_spans(passage: str) -> list[tuple[int, int]]:
    """Divide a passage into ordered sentences that keep every visible character.

    A missed boundary gives a longer quotation. No sentence is ever shortened.
    """
    edges = [0]
    for match in _SENTENCE_BREAK.finditer(passage):
        edges += [match.start(), match.end()]
    edges.append(len(passage))
    spans = []
    for start, end in zip(edges[::2], edges[1::2], strict=True):
        text = passage[start:end]
        if text.strip():
            start += len(text) - len(text.lstrip())
            spans.append((start, start + len(text.strip())))
    return spans


def _search_term(value: str) -> str:
    term = value.casefold()
    if term[0].isdigit():
        # German claims often cite English measurements. Normalize only the
        # matching key, never the text shown to the verifier.
        return re.sub(r"\s*(?:%|percent|prozent)$", "%", term.replace(",", "."))
    return term


def verification_excerpt(statement: str, excerpt: str, *, limit: int) -> str:
    """Choose one contiguous verbatim window, retaining context around matches."""
    if len(excerpt) <= limit:
        return excerpt
    terms = {_search_term(match[0]) for match in _TERM.finditer(statement)}
    hits = [
        (match.start(), match.end(), term)
        for match in _TERM.finditer(excerpt)
        if (term := _search_term(match[0])) in terms
    ]
    if not hits:
        return excerpt[:limit]
    # Score distinct terms once per window. Repeated boilerplate carries less
    # weight than a specific measurement. Do not rank by predicted agreement.
    counts = Counter(term for _, _, term in hits)
    weights = {
        term: (6 if term.endswith("%") else 2 if term[0].isdigit() else 1) / count
        for term, count in counts.items()
    }

    def score(start: int) -> float:
        end = start + limit
        positions: dict[str, int] = {}
        index = bisect_left(hits, start, key=lambda hit: hit[0])
        while index < len(hits):
            left, right, term = hits[index]
            if right > end:
                break
            margin = min(left - start, end - right)
            positions[term] = max(positions.get(term, 0), margin)
            index += 1
        return sum((limit + margin) * weights[term] for term, margin in positions.items())

    last = len(excerpt) - limit
    starts = [*range(0, last, max(1, limit // 4)), last]
    best = max(starts, key=score)
    return excerpt[best : best + limit]


def verification_context(
    statement: str,
    excerpt: str,
    quote: str | None = None,
    *,
    max_sentences: int = 12,
    max_chars: int = 1800,
) -> list[tuple[int, int]]:
    """Select whole neighboring sentences around the quote, or around the best match.

    Only a single passage beyond the character limit is cut. The spans always
    refer to the unchanged excerpt.
    """
    anchor = quote or verification_excerpt(statement, excerpt, limit=max_chars // 3)
    start = excerpt.find(anchor)
    if start < 0:
        return []
    end = start + len(anchor)
    spans = sentence_spans(excerpt)
    touched = [i for i, span in enumerate(spans) if span[0] < end and span[1] > start]
    if not touched:
        return []
    first, last = touched[0], min(touched[-1], touched[0] + max_sentences - 1)
    if spans[last][1] - spans[first][0] > max_chars:
        window = verification_excerpt(statement, quote or excerpt, limit=max_chars).strip()
        start = excerpt.index(window)
        return [(start, start + len(window))]
    grown = True
    while grown:
        grown = False
        for low, high in ((-1, 0), (0, 1)):
            left, right = first + low, last + high
            if (
                left >= 0
                and right < len(spans)
                and right - left < max_sentences
                and spans[right][1] - spans[left][0] <= max_chars
            ):
                first, last, grown = left, right, True
    return spans[first : last + 1]


def claim_content_sha256(claim: Claim) -> str:
    """Fingerprint normalized claim text without exposing it to observability."""
    normalized = re.sub(r"\s+", " ", claim.statement).strip().casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def unavailable_verification_summary(
    report: ResearchReport,
    *,
    status: VerificationStatus,
    failure_code: str | None = None,
) -> ClaimVerificationSummary:
    """Create a validated aggregate when shadow verification cannot execute."""
    evidence_ids = {record.id for record in report.evidence}
    cited_claims = [
        claim
        for claim in report.claims
        if any(evidence_id in evidence_ids for evidence_id in claim.evidence_ids)
    ]
    pair_count = sum(
        len({evidence_id for evidence_id in claim.evidence_ids if evidence_id in evidence_ids})
        for claim in report.claims
    )
    return ClaimVerificationSummary(
        status=status,
        claim_count=len(report.claims),
        cited_claim_count=len(cited_claims),
        pair_count=pair_count,
        unverifiable_claim_count=len(report.claims),
        not_checked_claim_count=len(report.claims),
        high_confidence_unsubstantiated_count=sum(
            claim.confidence is Confidence.HIGH for claim in report.claims
        ),
        failure_code=failure_code,
    )


def summarize_claim_verifications(
    report: ResearchReport,
    verifications: Sequence[ClaimEvidenceVerification],
) -> ClaimVerificationSummary:
    """Aggregate only unique, valid claim/citation pairs into privacy-safe metrics."""
    _, summary = evaluate_claim_verifications(report, verifications)
    return summary


def aggregate_claim_verdicts(
    claim_ids: Iterable[str],
    pair_verdicts: Iterable[tuple[str, ClaimVerificationVerdict]],
) -> dict[str, ClaimVerificationVerdict]:
    """Apply claim-level precedence to bound pairs, including unreviewed claims in totals only."""
    votes: dict[str, set[ClaimVerificationVerdict]] = {claim_id: set() for claim_id in claim_ids}
    for claim_id, verdict in pair_verdicts:
        votes[claim_id].add(verdict)
    precedence = (
        ClaimVerificationVerdict.CONTRADICTS,
        ClaimVerificationVerdict.SUPPORTS,
        ClaimVerificationVerdict.INSUFFICIENT,
    )
    return {
        claim_id: next(
            (verdict for verdict in precedence if verdict in verdicts),
            ClaimVerificationVerdict.UNVERIFIABLE,
        )
        for claim_id, verdicts in votes.items()
    }


def evaluate_claim_verifications(
    report: ResearchReport,
    verifications: Sequence[ClaimEvidenceVerification],
) -> tuple[list[ClaimEvidenceVerification], ClaimVerificationSummary]:
    """Keep the same bound verdicts in the checkpoint and the public aggregates."""
    claims = {claim.id: claim for claim in report.claims}
    evidence = {record.id: record for record in report.evidence}
    expected_pairs = {
        (claim.id, evidence_id)
        for claim in report.claims
        for evidence_id in claim.evidence_ids
        if evidence_id in evidence
    }
    bound: dict[tuple[str, str], ClaimEvidenceVerification] = {}
    for verification in verifications:
        pair = (verification.claim_id, verification.evidence_id)
        if pair not in expected_pairs or pair in bound:
            continue
        claim = claims[verification.claim_id]
        record = evidence[verification.evidence_id]
        if verification.claim_sha256 != claim_content_sha256(claim):
            continue
        if verification.evidence_sha256 != evidence_content_sha256(record):
            continue
        if verification.quote != bind_exact_quote(record, verification.quote):
            continue
        if verification.quote is None and verification.verdict in {
            ClaimVerificationVerdict.SUPPORTS,
            ClaimVerificationVerdict.CONTRADICTS,
        }:
            continue
        bound[pair] = verification

    claim_verdicts = aggregate_claim_verdicts(
        claims, ((row.claim_id, row.verdict) for row in bound.values())
    )
    counts = Counter(claim_verdicts.values())
    cited_claim_ids = {claim_id for claim_id, _ in expected_pairs}
    verified_claim_ids = {claim_id for claim_id, _ in bound}
    open_claim_ids = {claim_id for claim_id, _ in expected_pairs - bound.keys()}
    verified_pair_count = len(bound)
    status = (
        VerificationStatus.COMPLETE
        if verified_pair_count == len(expected_pairs)
        else VerificationStatus.PARTIAL
    )
    return list(bound.values()), ClaimVerificationSummary(
        status=status,
        failure_code=(
            verifications.failure_code.value
            if status is VerificationStatus.PARTIAL
            and isinstance(verifications, PartialClaimVerifications)
            and isinstance(verifications.failure_code, FailureCode)
            else None
        ),
        claim_count=len(report.claims),
        cited_claim_count=len(cited_claim_ids),
        verified_claim_count=len(verified_claim_ids),
        pair_count=len(expected_pairs),
        verified_pair_count=verified_pair_count,
        coverage_ratio=(
            len(verified_claim_ids) / len(cited_claim_ids) if cited_claim_ids else 0.0
        ),
        supported_claim_count=counts[ClaimVerificationVerdict.SUPPORTS],
        contradicted_claim_count=counts[ClaimVerificationVerdict.CONTRADICTS],
        insufficient_claim_count=counts[ClaimVerificationVerdict.INSUFFICIENT],
        unverifiable_claim_count=counts[ClaimVerificationVerdict.UNVERIFIABLE],
        not_checked_claim_count=sum(
            verdict is ClaimVerificationVerdict.UNVERIFIABLE
            and (claim_id not in cited_claim_ids or claim_id in open_claim_ids)
            for claim_id, verdict in claim_verdicts.items()
        ),
        high_confidence_unsubstantiated_count=sum(
            claim.confidence is Confidence.HIGH
            and claim_verdicts[claim.id] is not ClaimVerificationVerdict.SUPPORTS
            for claim in report.claims
        ),
        exact_quote_ratio=(
            sum(verification.quote is not None for verification in bound.values())
            / verified_pair_count
            if verified_pair_count
            else 0.0
        ),
    )


@dataclass(frozen=True)
class ClaimOutcome:
    """Name the records behind a claim verdict. None means that the check is incomplete."""

    verdict: ClaimVerificationVerdict | None
    supporting_ids: tuple[str, ...] = ()
    contradicting_ids: tuple[str, ...] = ()
    unchecked_ids: tuple[str, ...] = ()


def claim_outcomes(
    report: ResearchReport,
    verifications: Sequence[ClaimEvidenceVerification],
) -> dict[str, ClaimOutcome]:
    """Decide each claim from bound rows only and keep technical gaps visible.

    A missing check never becomes a negative verdict. A contradiction outweighs
    support from another record.
    """
    rows, _ = evaluate_claim_verifications(report, verifications)
    verdicts = {(row.claim_id, row.evidence_id): row.verdict for row in rows}
    known = {record.id for record in report.evidence}
    outcomes = {}
    for claim in report.claims:
        cited = [key for key in dict.fromkeys(claim.evidence_ids) if key in known]
        ids: dict[ClaimVerificationVerdict | None, tuple[str, ...]] = {}
        for key in cited:
            found = verdicts.get((claim.id, key))
            ids[found] = (*ids.get(found, ()), key)
        verdict: ClaimVerificationVerdict | None = None
        if ClaimVerificationVerdict.CONTRADICTS in ids:
            verdict = ClaimVerificationVerdict.CONTRADICTS
        elif ClaimVerificationVerdict.SUPPORTS in ids:
            verdict = ClaimVerificationVerdict.SUPPORTS
        elif cited and None not in ids:
            verdict = (
                ClaimVerificationVerdict.INSUFFICIENT
                if ClaimVerificationVerdict.INSUFFICIENT in ids
                else ClaimVerificationVerdict.UNVERIFIABLE
            )
        outcomes[claim.id] = ClaimOutcome(
            verdict,
            supporting_ids=ids.get(ClaimVerificationVerdict.SUPPORTS, ()),
            contradicting_ids=ids.get(ClaimVerificationVerdict.CONTRADICTS, ()),
            unchecked_ids=ids.get(None, ()),
        )
    return outcomes
