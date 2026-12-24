"""Deterministic boundaries for semantic claim verification."""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence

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

    claim_verdicts: dict[str, ClaimVerificationVerdict] = {}
    for claim in report.claims:
        verdicts = [
            verification.verdict
            for pair, verification in bound.items()
            if pair[0] == claim.id
        ]
        if ClaimVerificationVerdict.CONTRADICTS in verdicts:
            verdict = ClaimVerificationVerdict.CONTRADICTS
        elif ClaimVerificationVerdict.SUPPORTS in verdicts:
            verdict = ClaimVerificationVerdict.SUPPORTS
        elif ClaimVerificationVerdict.INSUFFICIENT in verdicts:
            verdict = ClaimVerificationVerdict.INSUFFICIENT
        else:
            verdict = ClaimVerificationVerdict.UNVERIFIABLE
        claim_verdicts[claim.id] = verdict

    cited_claim_ids = {claim_id for claim_id, _ in expected_pairs}
    verified_claim_ids = {claim_id for claim_id, _ in bound}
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
        supported_claim_count=sum(
            verdict is ClaimVerificationVerdict.SUPPORTS
            for verdict in claim_verdicts.values()
        ),
        contradicted_claim_count=sum(
            verdict is ClaimVerificationVerdict.CONTRADICTS
            for verdict in claim_verdicts.values()
        ),
        insufficient_claim_count=sum(
            verdict is ClaimVerificationVerdict.INSUFFICIENT
            for verdict in claim_verdicts.values()
        ),
        unverifiable_claim_count=sum(
            verdict is ClaimVerificationVerdict.UNVERIFIABLE
            for verdict in claim_verdicts.values()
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
