"""Qualifiers that a source never uses, and claims of no effect at all."""

import pytest

from abundance_research.application.wording import (
    cites_a_work,
    explain_equivalence,
    is_other_language,
    language_of,
    null_effect_note,
    without_finding_terms,
    without_labels,
    without_unstated_scope,
)
from abundance_research.domain import Claim

ABSTRACT = (
    "Call center employees who volunteered were randomly assigned to work from home or in the "
    "office for nine months. Home working led to a 13% increase in the whole firm."
)


@pytest.mark.parametrize(
    ("claimed", "plain"),
    [
        ("Vollständiges Homeoffice steigerte die Leistung.", "Homeoffice steigerte die Leistung."),
        ("Unter vollständigem Homeoffice stieg sie.", "Unter Homeoffice stieg sie."),
        ("Vollzeit-Homeoffice half.", "Homeoffice half."),
        ("Fully remote work helped.", "Remote work helped."),
        ("It was an entirely remote team.", "It was a remote team."),
        ("Die Leistung stieg dauerhaft um 13 %.", "Die Leistung stieg um 13 %."),
        ("Es gab einen signifikanten Anstieg.", "Es gab einen Anstieg."),
    ],
)
def test_a_qualifier_without_any_basis_in_the_source_is_removed(claimed, plain) -> None:
    assert without_unstated_scope(claimed, ABSTRACT) == plain


@pytest.mark.parametrize(
    ("claimed", "source"),
    [
        ("Vollständiges Homeoffice half.", f"{ABSTRACT} They worked fully from home."),
        ("Vollzeit-Homeoffice half.", f"{ABSTRACT} They worked from home five days a week."),
        ("Der signifikante Anstieg blieb.", f"{ABSTRACT} (P = 0.04)"),
        # Removal would turn or break these sentences.
        ("Der Anstieg war nicht signifikant höher.", ABSTRACT),
        ("Sie arbeiteten nicht vollständig im Homeoffice.", ABSTRACT),
        ("Die Umstellung war vollständig.", ABSTRACT),
        ("Vollständig oder teilweise im Homeoffice.", ABSTRACT),
        # Employment is another matter, and another language proves nothing.
        ("Vollzeit-Beschäftigte nahmen teil.", ABSTRACT),
        ("Vollständiges Homeoffice half.", "Le travail intégral à domicile a aidé."),
    ],
)
def test_other_qualifiers_stay(claimed, source) -> None:
    assert without_unstated_scope(claimed, source) == claimed


@pytest.mark.parametrize("unrelated", ["Full text and full-time employees.", "The complete dataset."])
def test_an_unrelated_use_of_the_word_is_no_basis(unrelated) -> None:
    changed = without_unstated_scope("Vollständiges Homeoffice half.", f"{ABSTRACT} {unrelated}")
    assert changed == "Homeoffice half."


def test_an_equivalence_test_is_no_proof_of_zero_effect() -> None:
    quote = "Null equivalence tests showed that hybrid working did not affect grades."
    for claim in ("Hybridarbeit beeinflusste die Noten nicht.", "Es gab keinen Einfluss auf Noten."):
        assert "genau null" in null_effect_note(claim, [quote], german=True)
    assert null_effect_note("Tests zeigten, dass sie die Noten nicht beeinflusste.", [quote], german=True)
    assert "exactly zero" in null_effect_note("It had no effect.", [quote], german=False)
    assert null_effect_note("It had no effect.", ["No equivalent job existed."], german=False) is None
    within = "Es gab keinen Effekt oberhalb der Grenze von 0,1 Punkten."
    assert null_effect_note(within, [quote], german=True) is None
    assert null_effect_note("Grades rose by 3 percent.", [quote], german=False) is None


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Die Kräne bewegten bei dichtem Nebel weniger Container als an klaren Tagen.", "de"),
        ("In dense fog, the cranes moved fewer containers than on clear days.", "en"),
        # A quoted title keeps its own language.
        ("Die Studie „Crane crews and the handling of containers in fog“ wurde im Hafen durchgeführt.", "de"),
        ("Crane Fog 2024", None),
        ("", None),
    ],
)
def test_the_language_of_a_sentence_is_told_only_if_clear(text, language) -> None:
    assert language_of(text) == language
    assert is_other_language(text, "de-DE") is (language == "en")
    assert not is_other_language(text, "fr") and not is_other_language(text, None)


@pytest.mark.parametrize(
    ("text", "source", "expected"),
    [
        ("C2: Crews moved fewer containers.", "", "Crews moved fewer containers."),
        ("Crews moved fewer containers (F3, F4).", "", "Crews moved fewer containers."),
        ("As C2 shows, crews moved less.", "", None),
        # The same characters can belong to the subject.
        ("Vitamin C2 helped (C2).", "Vitamin C2 was given.", "Vitamin C2 helped (C2)."),
        ("The F1 score rose.", "An F1 score of 0.8", "The F1 score rose."),
        ("Crane AC2 and C2-level staff moved less.", "", "Crane AC2 and C2-level staff moved less."),
    ],
)
def test_labels_of_a_prompt_never_stay_in_the_prose(text, source, expected) -> None:
    assert without_labels(text, source) == expected


@pytest.mark.parametrize(
    ("title", "cites"),
    [
        ("Modified Title: Example (1999) on crane crews", True),
        ("Summary of Example and Sample (2004a)", True),
        ("Example et al. (2011): crews in fog", True),
        ("Crane crews in dense fog (2024)", False),
        ("Crane crews in dense fog", False),
    ],
)
def test_a_title_can_name_the_work_that_a_page_is_about(title, cites) -> None:
    assert cites_a_work(title) is cites


def null_claim(statement: str, quote: str) -> Claim:
    return Claim(statement=statement, evidence_ids=["e"], quotes={"e": quote})


def explained(statement: str, quote: str, german: bool) -> bool:
    """Require the same decision for the claim and for a summary that cites it."""
    note = null_effect_note(statement, [quote], german=german)
    claim = null_claim(statement, quote)
    summary = explain_equivalence([("In short.", [claim]), ("Again.", [claim])], german=german)
    assert summary == [f"In short. {note}" if note else "In short.", "Again."]
    assert claim.statement == statement
    return note is not None


@pytest.mark.parametrize("german", [True, False])
@pytest.mark.parametrize(
    ("statement", "quote"),
    [
        ("Die Maßnahme veränderte die Wartezeit nicht.", "An equivalence test showed no change in waiting time."),
        ("Licht hatte keinen Einfluss auf die Ernte.", "Äquivalenztests ergaben, dass Licht die Ernte nicht beeinflusste."),
        ("The filter had no effect on flow.", "Der Äquivalenztest zeigte keinen Effekt auf den Durchfluss."),
        ("Light did not affect yield.", "Null equivalence tests confirmed that light did not affect yield."),
        # The claim itself names the test, so the reader has to know what it means.
        ("Äquivalenztests zeigten, dass Licht die Ernte nicht beeinflusste.", "Yield was the same. Tests were run."),
        ("In an equivalence test, light had no effect on yield.", "Yield was the same. Tests were run."),
    ],
)  # fmt: skip
def test_claim_and_summary_explain_an_equivalence_test(statement, quote, german) -> None:
    assert explained(statement, quote, german)


@pytest.mark.parametrize("german", [True, False])
@pytest.mark.parametrize(
    ("statement", "quote"),
    [
        # One-sided tests ask another question.
        ("Es gab keinen Unterschied bei den Kosten.", "Non-inferiority was shown, with no difference in costs."),
        ("Die Therapie zeigte keinen Unterschied und war nicht unterlegen.", "Die Nichtunterlegenheit wurde belegt."),
        ("The non-inferiority trial found no difference.", "Equivalence tests showed no difference."),
        ("Die Studie zur Nichtunterlegenheit fand keinen Unterschied.", "Äquivalenztests zeigten keinen Unterschied."),
        # A result that is merely not significant.
        ("Es gab keinen signifikanten Effekt auf die Kosten.", "Equivalence tests showed no effect on costs."),
        ("There was no significant effect on costs.", "Äquivalenztests zeigten keinen Effekt auf die Kosten."),
        ("Es gab keinen Effekt auf die Kosten.", "We found no significant effect on costs."),
        ("There was no effect on costs.", "Der Effekt auf die Kosten war nicht signifikant."),
        # The test was planned, failed or gave no answer.
        ("Es gab keinen Effekt auf die Kosten.", "An equivalence test was planned, and there was no effect on costs."),
        ("There was no effect on costs.", "The equivalence test failed to show that there was no effect on costs."),
        ("Es gab keinen Effekt auf die Kosten.", "Der Äquivalenztest scheiterte, obwohl kein Effekt auf die Kosten auffiel."),
        ("There was no effect on costs.", "Der Äquivalenztest zeigte nicht, dass es keinen Effekt auf die Kosten gab."),
        # The test belongs to another outcome.
        ("Es gab keinen Effekt auf die Kosten.", "Equivalence tests showed no change in quality. Costs did not differ."),
        ("There was no effect on costs.", "Äquivalenztests zeigten keinen Effekt auf die Güte. Die Kosten blieben gleich."),
        # Another meaning of the word, a stated margin and an effect.
        ("There was no effect on costs.", "Groups were of equivalent size at the start."),
        ("Es gab keinen Effekt oberhalb der Grenze von 2 mm.", "Equivalence tests showed no effect beyond 2 mm."),
        ("Costs rose by 4%.", "Equivalence tests showed no change in quality."),
    ],
)  # fmt: skip
def test_other_results_suggest_no_equivalence(statement, quote, german) -> None:
    assert not explained(statement, quote, german)


def test_the_note_does_not_claim_that_a_test_was_passed() -> None:
    statement = "In an equivalence test, light had no effect."
    german, english = (null_effect_note(statement, [], german=value) for value in (True, False))
    assert german == (
        "Zur Einordnung: Ein Äquivalenztest prüft, ob eine Wirkung innerhalb festgelegter Grenzen "
        "liegt. Auch ein erfolgreicher Test würde nicht zeigen, dass sie genau null ist."
    )
    assert english == (
        "For context: An equivalence test checks whether an effect lies within set margins. "
        "Even a successful test would not show that it is exactly zero."
    )


@pytest.mark.parametrize(
    ("note", "plain"),
    [
        ("Die Spanne ist im Finding nicht genannt.", "Die Spanne ist in der zitierten Textstelle nicht genannt."),
        ("Im Finding fehlt die Dauer.", "In der zitierten Textstelle fehlt die Dauer."),
        ("Das Finding nennt keine Dauer.", "Die zitierte Textstelle nennt keine Dauer."),
        ("Laut Finding gilt das nur im Winter.", "Laut der zitierten Textstelle gilt das nur im Winter."),
        ("In den Findings fehlt die Dauer.", "In den zitierten Textstellen fehlt die Dauer."),
        # English prose, compounds and phrases without a clear case stay.
        ("The finding does not state the duration.", None),
        ("Im Finding-Nemo-Test fehlte die Dauer.", None),
        ("Mehrere Findings sind älter.", None),
    ],
)  # fmt: skip
def test_german_notes_do_not_use_the_internal_name_of_a_passage(note, plain) -> None:
    assert without_finding_terms(note) == (plain or note)
