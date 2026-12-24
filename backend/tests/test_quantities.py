"""Rates that lost their unit, with formulations from live runs."""

import pytest

from abundance_research.application.quantities import (
    adds_number,
    foreign_numbers,
    keeps_core,
    lacks_unit,
    unit_conflict,
    unit_issue,
)


@pytest.mark.parametrize(
    "text",
    [
        "Die Kündigungsrate lag bei 7,20 in der Kontrollgruppe und 4,80 in der Hybridgruppe.",
        "Attrition rates were 7.20 versus 4.80.",
        "Die Attrition betrug in der Kontrollgruppe 7,20 und in der Behandlungsgruppe 4,80 (P=0,043).",
        "Die Prävalenz lag bei 3,4 und 5,1.",
        "The attrition rate was 7.20 in one group. In the other, 4.8% left.",
    ],
)
def test_a_bare_rate_is_recognized(text: str) -> None:
    assert lacks_unit(text)


@pytest.mark.parametrize(
    "text",
    [
        "Attrition rates were 7.2 and 4.8 percent.",
        "Die Kündigungsrate sank von 7,2 % auf 4,8 % (p = 0,02).",
        "The attrition rate fell by 2.4 percentage points.",
        "The attrition rate fell by a third among 1,612 employees in 2021.",
        "The hazard ratio for the attrition rate was 1.35.",
        "Employees rated their satisfaction 7.8 out of 10.",
        "Mean satisfaction was 7.8 and 5.4.",
        "Mortality was 3.4 deaths per 1,000 births.",
        "Die Inzidenz lag bei 12,5 Fällen pro 100.000.",
        "Attrition was measured after 7.5 months.",
        "The effect was significant above 120 minutes (p = .021).",
    ],
)
def test_other_numbers_need_no_unit(text: str) -> None:
    assert not lacks_unit(text)


LIVE_CLAIM = (
    "Die Studie berichtet, dass hybrides Homeoffice die Abwanderung um 2,4 % senkte, was bei einer "
    "Kontrollgruppenbasis von 7,2 % einer Reduktion um ein Drittel (33 %) entsprach (Mittelwerte "
    "7,20 vs. 4,80; t(1610) = 2,02, P = 0,043)."
)


@pytest.mark.parametrize(
    ("text", "change", "points"),
    [
        (LIVE_CLAIM, "2,4", False),
        ("The share rose from 40% to 60%, a 20% increase.", "20", False),
        ("Die Quote stieg von 12 % auf 18 %, also um 6 Prozent.", "6", False),
        ("Turnover fell by 33 percentage points, from 7.2% to 4.8%.", "33", True),
    ],
)
def test_a_change_that_only_fits_the_other_unit_is_a_conflict(text, change, points) -> None:
    conflict = unit_conflict(text)
    assert (conflict.change, conflict.points) == (change, points)
    # The explanation repeats reported values and computes none.
    assert not adds_number(conflict.explain(german=True), text)


@pytest.mark.parametrize(
    "text",
    [
        "Turnover fell by 33% (7.2% versus 4.8%).",
        "Turnover fell by 2.4 percentage points, from 7.2% to 4.8%.",
        "The share rose from 40% to 60%, a 50% increase.",
        # Both readings fit, neither fits, or there is nothing to compare.
        "The index fell from 100% to 80%, a 20% decrease.",
        "Sales rose by 10%. Of all users, 45% stayed and 60% returned.",
        "Turnover fell by 2.4%.",
        # A count and a range of changes, as in a live claim about another study.
        "Bei über 10.000 Fachkräften fiel die Produktivität um 8 %–19 %.",
        "Bei 12,5 % der Teams sank die Leistung um 8 bis 19 %, sonst um 4,5 %.",
        # Intervals, statistics and durations are no group values.
        "It fell by 5% (95% CI 2.1 to 7.1).",
        "It fell by 2.4% (t(1610) = 4.8, d = 7.2).",
        "It fell by 2.4% after 7.2 months instead of 4.8 months.",
    ],
)
def test_consistent_or_undecidable_changes_are_left_alone(text) -> None:
    assert unit_conflict(text) is None


def test_the_values_may_stand_in_the_source() -> None:
    claim = "Hybride Arbeit senkte die Abwanderung um 2,4 %."
    source = "We ran a trial. Attrition was 2.4% lower (means 7.20 vs. 4.80). Pay rose from 7.2% to 4.8%."
    assert unit_conflict(claim, [source]).values == ("7.20", "4.80")
    assert unit_conflict("Die Abwanderung sank um 9 %.", [source]) is None


def test_new_numbers_are_found_across_notations() -> None:
    assert not adds_number("1.612 Beschäftigte, 7,2 %", "1,612 employees, 7.20%")
    assert adds_number("um 3 %", "um 2 %")


def test_a_missing_unit_is_taken_only_from_the_source() -> None:
    claim = "Attrition was 7.20 in the control group and 4.80 in the hybrid group (P = 0.043)."
    known = unit_issue(claim, ["In the control group, 7.2% left, and 4.8 percent in the other."])
    assert known.values == ("7.20", "4.80") and known.percent_in_source
    assert "in percent elsewhere" in known.explain(german=False)
    unknown = unit_issue(claim, ["Only 7.2% left in one group."])
    assert not unknown.percent_in_source and "fehlt die Einheit" in unknown.explain(german=True)
    assert unit_issue("Attrition was 7.2% and 4.8%.") is None


def test_details_from_elsewhere_are_found_and_the_core_must_stay() -> None:
    passage = "Attrition was 7.20% in the control group and 4.80% with hybrid work (P = 0.043)."
    long = "Die Studie (2024) mit 1.612 Beschäftigten fand 7,20% und 4,80% (P = 0,043)."
    assert foreign_numbers(long, passage) == ["2024", "1.612"]
    assert keeps_core("Die Quoten lagen bei 7,2 % und 4,8 % (P = 0,043).", long, passage)
    assert not keeps_core("Die Quote lag bei 4,8 % (P = 0,043).", long, passage)
    assert not keeps_core("Die Quoten von 1.612 lagen bei 7,2 % und 4,8 % (P = 0,043).", long, passage)
