"""Qualifiers that a source never uses, and claims of no effect at all."""

import pytest

from abundance_research.application.wording import (
    null_effect_note,
    without_unstated_scope,
)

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
