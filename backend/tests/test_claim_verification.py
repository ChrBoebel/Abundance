import pytest

from abundance_research.application.claim_verification import (
    PartialClaimVerifications,
    claim_content_sha256,
    claim_outcomes,
    summarize_claim_verifications,
    unavailable_verification_summary,
    verification_context,
    verification_excerpt,
    verification_quote,
)
from abundance_research.application.errors import FailureCode
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationVerdict,
    Confidence,
    EvidenceRecord,
    ResearchReport,
    VerificationStatus,
)


def report_fixture() -> ResearchReport:
    first = EvidenceRecord(
        id="ev-support",
        title="Measured result",
        url="https://example.org/result",
        excerpt="The controlled evaluation measured a 12 percent reduction.",
    )
    second = EvidenceRecord(
        id="ev-challenge",
        title="Replication",
        url="https://example.org/replication",
        excerpt="The independent replication found no statistically significant reduction.",
    )
    return ResearchReport(
        inquiry_id="inq-test",
        title="Verification fixture",
        summary="A bounded test report.",
        claims=[
            Claim(
                id="claim-supported",
                statement="The controlled evaluation measured a reduction.",
                evidence_ids=[first.id],
                confidence=Confidence.HIGH,
            ),
            Claim(
                id="claim-mixed",
                statement="Every evaluation measured a reduction.",
                evidence_ids=[first.id, second.id],
                confidence=Confidence.HIGH,
            ),
            Claim(
                id="claim-unlinked",
                statement="A future replication will confirm the result.",
                confidence=Confidence.HIGH,
            ),
        ],
        evidence=[first, second],
    )


def verification(
    report: ResearchReport,
    *,
    claim_id: str,
    evidence_id: str,
    verdict: ClaimVerificationVerdict,
    quote: str | None,
) -> ClaimEvidenceVerification:
    claim = next(item for item in report.claims if item.id == claim_id)
    evidence = next(item for item in report.evidence if item.id == evidence_id)
    return ClaimEvidenceVerification(
        claim_id=claim_id,
        evidence_id=evidence_id,
        verdict=verdict,
        quote=quote,
        confidence=Confidence.HIGH,
        claim_sha256=claim_content_sha256(claim),
        evidence_sha256=evidence_content_sha256(evidence),
        verifier_version="claim-verification-v1",
    )


def test_claim_hash_is_stable_across_whitespace_and_case() -> None:
    first = Claim(statement="A measured RESULT")
    second = Claim(statement="  a   measured result  ")

    assert claim_content_sha256(first) == claim_content_sha256(second)


def test_excerpt_selection_is_verbatim_deterministic_and_preserves_a_contradiction() -> None:
    statement = "Die Pilotstudie 2025 ergab eine Verkürzung der Dauer um 55,8 %."
    relevant = "The change was NOT a reduction. Duration increased by 55.8 percent."
    source = "Pilotstudie 2025. " * 300 + relevant + " Further discussion." * 300

    selected = verification_excerpt(statement, source, limit=500)

    assert len(selected) == 500
    assert selected in source
    assert relevant in selected
    assert selected == verification_excerpt(statement, source, limit=500)


def test_excerpt_selection_handles_lexical_matches_and_no_matching_terms() -> None:
    source = "A long introduction. " * 300 + "The replication lacked a control group."
    selected = verification_excerpt("Replication and control group", source, limit=500)

    assert selected == source[-500:]
    assert verification_excerpt("Unrelated question", source, limit=500) == source[:500]
    assert verification_excerpt("Anything", "Short text.", limit=500) == "Short text."


def test_excerpt_selection_distinguishes_relative_percent_and_percentage_points() -> None:
    relative = "A newsletter reported a 4% increase."
    absolute = "The difference was 4 percentage points and was not statistically significant."
    source = relative + " Further discussion." * 300 + absolute

    assert relative in verification_excerpt("Anstieg um 4 %.", source, limit=500)
    assert absolute in verification_excerpt("Anstieg um 4 Prozentpunkte.", source, limit=500)


@pytest.mark.parametrize(
    ("proposed", "passage"),
    [
        ("12 percent.", "112\npercent."),
        ("12 percent.", "-12\npercent."),
        ("12 percent.", "12\npercentages."),
        ("12 percent.", "12\nPercent."),
        ("12 percent.", "12\npercent"),
        ("12 percent.", "12\tpercent. 12\npercent."),
        ("word word", "word\tword\nword"),
        ("12 percent.", "12" + " " * 2000 + "percent."),
        ("fell by 12 percent.", "fell by at most 12\npercent."),
    ],
)
def test_whitespace_recovery_rejects_changed_ambiguous_or_overlong_spans(
    proposed: str, passage: str
) -> None:
    assert verification_quote(proposed, passage) is None


def test_only_known_batch_failures_reach_partial_summaries() -> None:
    report = report_fixture()
    row = verification(
        report,
        claim_id="claim-supported",
        evidence_id="ev-support",
        verdict=ClaimVerificationVerdict.UNVERIFIABLE,
        quote=None,
    )
    ordinary = summarize_claim_verifications(report, [row])
    assert ordinary.status is VerificationStatus.PARTIAL
    assert ordinary.failure_code is None
    assert ordinary.verified_pair_count == 1
    assert ordinary.supported_claim_count == 0

    partial = PartialClaimVerifications([row], FailureCode.RATE_LIMITED)
    assert summarize_claim_verifications(report, partial).failure_code == "rate_limited"
    setattr(partial, "failure_code", "private provider detail")
    assert summarize_claim_verifications(report, partial).failure_code is None


def test_summary_uses_contradiction_precedence_and_counts_unlinked_claims() -> None:
    report = report_fixture()
    results = [
        verification(
            report,
            claim_id="claim-supported",
            evidence_id="ev-support",
            verdict=ClaimVerificationVerdict.SUPPORTS,
            quote="measured a 12 percent reduction",
        ),
        verification(
            report,
            claim_id="claim-mixed",
            evidence_id="ev-support",
            verdict=ClaimVerificationVerdict.SUPPORTS,
            quote="measured a 12 percent reduction",
        ),
        verification(
            report,
            claim_id="claim-mixed",
            evidence_id="ev-challenge",
            verdict=ClaimVerificationVerdict.CONTRADICTS,
            quote="found no statistically significant reduction",
        ),
    ]

    summary = summarize_claim_verifications(report, results)

    assert summary.status is VerificationStatus.COMPLETE
    assert summary.claim_count == 3
    assert summary.cited_claim_count == 2
    assert summary.verified_claim_count == 2
    assert summary.pair_count == 3
    assert summary.verified_pair_count == 3
    assert summary.coverage_ratio == 1
    assert summary.supported_claim_count == 1
    assert summary.contradicted_claim_count == 1
    assert summary.unverifiable_claim_count == 1
    assert summary.high_confidence_unsubstantiated_count == 2
    assert summary.exact_quote_ratio == 1


def test_summary_rejects_invented_pairs_hashes_quotes_and_duplicates() -> None:
    report = report_fixture()
    valid = verification(
        report,
        claim_id="claim-supported",
        evidence_id="ev-support",
        verdict=ClaimVerificationVerdict.SUPPORTS,
        quote="measured a 12 percent reduction",
    )
    invented_pair = valid.model_copy(update={"evidence_id": "ev-invented"})
    wrong_hash = valid.model_copy(update={"claim_sha256": "0" * 64})
    invented_quote = valid.model_copy(update={"quote": "A fabricated quotation."})
    duplicate = valid.model_copy(update={"verdict": ClaimVerificationVerdict.CONTRADICTS})

    summary = summarize_claim_verifications(
        report,
        [invented_pair, wrong_hash, invented_quote, valid, duplicate],
    )

    assert summary.status is VerificationStatus.PARTIAL
    assert summary.verified_pair_count == 1
    assert summary.supported_claim_count == 1
    assert summary.contradicted_claim_count == 0
    assert summary.high_confidence_unsubstantiated_count == 2


def test_decisive_verdicts_require_a_quote_even_from_a_custom_verifier() -> None:
    report = report_fixture()
    rows = [
        verification(
            report,
            claim_id="claim-mixed",
            evidence_id="ev-support",
            verdict=ClaimVerificationVerdict.SUPPORTS,
            quote=None,
        ),
        verification(
            report,
            claim_id="claim-mixed",
            evidence_id="ev-challenge",
            verdict=ClaimVerificationVerdict.CONTRADICTS,
            quote=None,
        ),
    ]

    summary = summarize_claim_verifications(report, rows)

    assert summary.verified_pair_count == 0
    assert summary.unverifiable_claim_count == len(report.claims)
    assert summary.status is VerificationStatus.PARTIAL


def test_unavailable_summary_never_claims_semantic_support() -> None:
    report = report_fixture()

    summary = unavailable_verification_summary(
        report,
        status=VerificationStatus.UNAVAILABLE,
        failure_code="provider_unavailable",
    )

    assert summary.status is VerificationStatus.UNAVAILABLE
    assert summary.supported_claim_count == 0
    assert summary.unverifiable_claim_count == 3
    assert summary.high_confidence_unsubstantiated_count == 3
    assert summary.failure_code == "provider_unavailable"


def row_for(report, claim_index, evidence_id, verdict):
    claim = report.claims[claim_index]
    record = next(item for item in report.evidence if item.id == evidence_id)
    return ClaimEvidenceVerification(
        claim_id=claim.id,
        evidence_id=evidence_id,
        verdict=verdict,
        quote=record.excerpt,
        claim_sha256=claim_content_sha256(claim),
        evidence_sha256=evidence_content_sha256(record),
        verifier_version="test",
    )


def test_outcomes_name_the_records_behind_each_verdict() -> None:
    report = report_fixture()
    supports, contradicts = (
        ClaimVerificationVerdict.SUPPORTS,
        ClaimVerificationVerdict.CONTRADICTS,
    )
    rows = [
        row_for(report, 1, "ev-support", supports),
        row_for(report, 1, "ev-challenge", contradicts),
    ]
    mixed = claim_outcomes(report, rows)
    assert mixed["claim-mixed"].verdict is contradicts
    assert mixed["claim-mixed"].supporting_ids == ("ev-support",)
    assert mixed["claim-mixed"].contradicting_ids == ("ev-challenge",)
    assert mixed["claim-supported"].unchecked_ids == ("ev-support",)
    # No cited record means that nothing was checked.
    assert mixed["claim-unlinked"].verdict is None
    assert claim_outcomes(report, rows[:1])["claim-mixed"].verdict is supports


def test_a_missing_check_never_becomes_a_negative_verdict() -> None:
    report = report_fixture()
    for verdict in (
        ClaimVerificationVerdict.INSUFFICIENT,
        ClaimVerificationVerdict.UNVERIFIABLE,
    ):
        first = row_for(report, 1, "ev-support", verdict)
        assert claim_outcomes(report, [first])["claim-mixed"].verdict is None
        both = [first, row_for(report, 1, "ev-challenge", verdict)]
        assert claim_outcomes(report, both)["claim-mixed"].verdict is verdict


def test_outcomes_ignore_rows_for_changed_text_or_foreign_quotes() -> None:
    report = report_fixture()
    good = row_for(report, 0, "ev-support", ClaimVerificationVerdict.SUPPORTS)
    foreign = good.model_copy(update={"quote": report.evidence[1].excerpt})
    unquoted = good.model_copy(update={"quote": None})
    for bad in (foreign, unquoted):
        assert claim_outcomes(report, [bad])["claim-supported"].verdict is None
    report.claims[0].statement += " It was large."
    assert claim_outcomes(report, [good])["claim-supported"].verdict is None


def test_summary_separates_unchecked_from_unverifiable_claims() -> None:
    report = report_fixture()
    row = row_for(report, 0, "ev-support", ClaimVerificationVerdict.UNVERIFIABLE)
    summary = summarize_claim_verifications(report, [row])
    assert summary.unverifiable_claim_count == 3
    assert summary.not_checked_claim_count == 2
    unavailable = unavailable_verification_summary(
        report, status=VerificationStatus.UNAVAILABLE
    )
    assert unavailable.not_checked_claim_count == 3


def test_context_keeps_whole_neighboring_sentences_within_both_limits() -> None:
    sentences = [f"Sentence number {i} is written here." for i in range(60)]
    excerpt = " ".join(sentences)
    spans = verification_context("x", excerpt, sentences[30])
    texts = [excerpt[start:end] for start, end in spans]
    assert len(texts) == 12
    assert sentences[30] in texts
    assert texts == sentences[sentences.index(texts[0]) :][:12]
    short = verification_context("x", excerpt, sentences[30], max_chars=120)
    assert sentences[30] in [excerpt[start:end] for start, end in short]
    assert short[-1][1] - short[0][0] <= 120
    assert verification_context("x", excerpt, "Not in the text.") == []


def test_context_cuts_only_a_passage_beyond_the_limit() -> None:
    excerpt = "word " * 1000 + "costs fell by 12 percent " + "word " * 1000
    [(start, end)] = verification_context("Die Kosten sanken um 12 Prozent.", excerpt)
    assert end - start <= 1800
    assert "costs fell by 12 percent" in excerpt[start:end]
    [(start, end)] = verification_context("x", excerpt, "costs fell by 12 percent")
    assert excerpt[start:end] == "costs fell by 12 percent"
