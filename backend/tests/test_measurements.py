import pytest

from abundance_research.adapters.models import (
    ClaimVerificationBatchDraft,
    ClaimVerificationItemDraft,
    OpenRouterResearchModel,
)
from abundance_research.application.rendering import finalize_report
from abundance_research.domain import (
    Claim,
    ClaimVerificationVerdict,
    EvidenceRecord,
    ResearchReport,
    SourceAssessment,
)


def source(text: str, *, primary: bool = False) -> EvidenceRecord:
    return EvidenceRecord(
        title="Results",
        url="https://study.example/results",
        excerpt=text,
        assessment=SourceAssessment(is_primary=primary),
    )


def verify(statement: str, quote: str, verdict=ClaimVerificationVerdict.SUPPORTS):
    # Only the bound quote may decide whether to override a verdict.
    record = source(f"Elsewhere, a non-significant difference of 7 percentage points. {quote}")
    claim = Claim(statement=statement, evidence_ids=[record.id])
    item = ClaimVerificationItemDraft(
        claim_id=claim.id, evidence_id=record.id, verdict=verdict, quote=quote
    )
    return OpenRouterResearchModel.bind_verifications(
        [(claim, record)], ClaimVerificationBatchDraft(verifications=[item])
    )[0]


@pytest.mark.parametrize(
    "statement, quote, reason",
    [
        ("Die Quote stieg um 7 %.", "An increase of 7 percentage points.", "percentage points"),
        ("A 3.5 percent drop.", "Ein Rückgang um 3,50 Prozentpunkte.", "percentage points"),
        ("Ein Plus von 7 Prozentpunkten.", "An increase of 7%.", "percentage points"),
        ("AI had no effect.", "The difference was not statistically significant.", "significance"),
        ("Das Modell hatte keinen Einfluss.", "No significant effect was found.", "significance"),
        ("The trial found no effect.", "Der Effekt war statistisch nicht signifikant.", "significance"),
        ("No effect.", "Statistically insignificant.", "significance"),
        ("Kein Effekt.", "Keine statistische Signifikanz.", "significance"),
    ],
)
def test_insufficient_quotes_keep_the_verbatim_text(statement, quote, reason) -> None:
    result = verify(statement, quote)
    assert result.verdict is ClaimVerificationVerdict.INSUFFICIENT
    assert result.quote == quote
    assert reason in " ".join(result.limitations)
    contrary = verify(statement, quote, ClaimVerificationVerdict.CONTRADICTS)
    assert contrary.verdict is ClaimVerificationVerdict.CONTRADICTS


@pytest.mark.parametrize(
    "statement, quote",
    [
        ("Die Quote stieg um 7 Prozent.", "A rise of 7%."),
        ("A 7 percentage point increase.", "Ein Anstieg um 7 Prozentpunkte."),
        ("A 7-percentage-point increase.", "An increase of 7 percent points."),
        ("A 7% increase.", "7% overall, 7 percentage points for one group."),
        ("A 7% increase.", "The difference was 17 percentage points."),
        ("A 7% increase.", "The difference was 0.7 percentage points."),
        ("No statistically significant effect.", "The effect was non-significant."),
        ("Es gab keinen signifikanten Effekt.", "The effect was not significant."),
        ("No evidence of an effect.", "The difference was not statistically significant."),
        ("The study could not rule out no effect.", "The effect was non-significant."),
        ("The treatment had no effect.", "The treatment had no effect."),
        ("It had no effect.", "No significant problems were reported."),
        ("Es gab keinen Effekt.", "Keine signifikanten Kosten."),
    ],
)
def test_ambiguous_or_unrelated_measurements_leave_the_verdict_alone(statement, quote) -> None:
    assert verify(statement, quote).verdict is ClaimVerificationVerdict.SUPPORTS


@pytest.mark.parametrize(
    "language, statement, excerpt, primary, caution",
    [
        ("de-DE", "Anstieg um 7 Prozent.", "Up by 7%.", False, "Primärquelle"),
        ("en", "Up by 7 percentage points.", "Up by 7 percentage points.", False, "primary"),
        ("de", "Anstieg um 7 Prozent.", "Up by 7 percentage points.", True, "Prozentpunkte"),
        ("en", "There was no effect.", "No statistically significant effect.", True, "significance"),
        ("de", "Es gab keinen Effekt.", "Keine signifikante Wirkung.", False, "Signifikanz"),
        ("en", "An increase of 7%.", "An increase of 7 percent.", True, None),
        ("en", "The sample included 7 people.", "7 participants.", False, None),
        ("en", "The 95% CI includes zero.", "The 95% CI includes zero.", False, None),
    ],
)
def test_only_cited_records_inform_localized_cautions(
    language, statement, excerpt, primary, caution
) -> None:
    record = source(excerpt, primary=primary)
    claim = Claim(statement=statement, evidence_ids=[record.id])
    draft = ResearchReport(inquiry_id="i", title="Study", summary="Results", claims=[claim])
    unrelated = source("A non-significant estimate of 7 percentage points.", primary=True)
    report = finalize_report(draft, evidence=[record, unrelated], language=language)

    notes = report.claims[0].uncertainty_notes
    if caution:
        assert len(notes) == 1
        assert caution in notes[0] and notes[0] in report.markdown
    else:
        assert not notes
    assert report == finalize_report(report, language=language)
    assert not claim.uncertainty_notes
