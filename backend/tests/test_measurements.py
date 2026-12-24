import pytest

from abundance_research.adapters.verification import ClaimAnswer, bind_verdict
from abundance_research.application.measurements import measurement_cautions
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
    elsewhere = "Elsewhere, a non-significant difference of 7 percentage points. "
    record = source(elsewhere + quote)
    claim = Claim(statement=statement, evidence_ids=[record.id])
    spans = [(0, len(elsewhere.strip())), (len(elsewhere), len(record.excerpt))]
    contradicts = verdict is ClaimVerificationVerdict.CONTRADICTS
    draft = ClaimAnswer(
        first_sentence=2,
        sentence_count=1,
        subject="same",
        period="same",
        conflict="different_value" if contradicts else "none",
        gap="none",
    )
    result = bind_verdict(claim, record, draft, spans)
    assert result is not None
    return result


@pytest.mark.parametrize(
    "statement, quote, reason",
    [
        ("Die Quote stieg um 7 %.", "An increase of 7 percentage points.", "percentage points"),
        ("A 3.5 percent drop.", "Ein Rückgang um 3,50 Prozentpunkte.", "percentage points"),
        ("Ein Plus von 7 Prozentpunkten.", "An increase of 7%.", "percentage points"),
        ("Die Gruppe war 55,8 % schneller.", "Finishers took 55.80% less time.", "speed"),
        ("A 55.8% reduction in completion time.", "Die Geschwindigkeit stieg um 55,8 Prozent.", "speed"),
        ("Throughput increased by 19%.", "Die Bearbeitungszeit sank um 19 %.", "speed"),
        ("They took 19% longer.", "Sie waren 19 Prozent langsamer.", "speed"),
        ("Verkürzung der Dauer um 19 %.", "Eine Geschwindigkeitssteigerung von 19 %.", "speed"),
        ("A 19% speed increase.", "They reduced completion time by 19%.", "speed"),
        ("Processing rate rose by 19%.", "Die Dauer war um 19 % kürzer.", "speed"),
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
        ("Sie waren 55,8 % schneller.", "They finished 55.8% faster."),
        ("Sie brauchten 55,8 % weniger Zeit.", "Duration fell by 55.8%."),
        ("They finished 55.8% faster.", "They took 15.8% less time."),
        ("They finished faster.", "They took 55.8% less time."),
        ("They finished 55.8% faster.", "Time was measured. 55.8% of participants finished."),
        ("The success rate increased by 19%.", "Time increased by 19%."),
        ("They were not 19% slower.", "Time increased by 19%."),
        ("A 19% speed increase.", "Sie brauchten nicht 19 % weniger Zeit."),
        ("A 19% speed increase.", "They took up to 19% less time."),
        ("A 19% speed increase.", "They took 19% less time (not statistically significant)."),
        ("They finished 19% faster.", "Time decreased by 19% (95% CI 10–28%)."),
        ("They finished 19% faster.", "19% less time and 19% faster."),
        ("They finished 19% faster.", "19% less time and 7% more throughput."),
        ("They finished 19% faster.", "The file was 19% longer."),
        ("They finished 0% faster.", "They took 0% less time."),
        ("They finished 19% faster.", "Both time and speed increased by 19%."),
        ("19 percentage points faster.", "19 percentage points less time."),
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


def test_mixed_citations_do_not_establish_a_change_of_measure() -> None:
    passages = ["They took 19% less time.", "Durchsatz stieg um 19 Prozent."]
    assert not measurement_cautions("They finished 19% faster.", passages)


@pytest.mark.parametrize(
    "language, statement, excerpt, primary, caution",
    [
        ("de-DE", "Anstieg um 7 Prozent.", "Up by 7%.", False, "Primärquelle"),
        ("en", "Up by 7 percentage points.", "Up by 7 percentage points.", False, "primary"),
        ("de", "Anstieg um 7 Prozent.", "Up by 7 percentage points.", True, "Prozentpunkte"),
        ("de", "55,8 Prozent schneller.", "They took 55.8% less time.", True, "Geschwindigkeit"),
        ("en", "A 19% increase in time.", "They were 19% slower.", True, "speed"),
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
