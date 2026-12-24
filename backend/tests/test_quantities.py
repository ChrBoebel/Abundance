"""Rates that lost their unit, with formulations from live runs."""

import pytest

from abundance_research.application.quantities import (
    adds_number,
    foreign_numbers,
    keeps_core,
    lacks_unit,
    states_value,
    unit_conflict,
    unit_issue,
    without_restated_change,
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


@pytest.mark.parametrize("test", ["t(1610) = 2,02", "F(1, 1608) = 4,08", "χ²(3) = 7,81", "z = −2,02", "t=2,0"])
def test_a_test_statistic_is_no_rate_without_a_unit(test: str) -> None:
    text = f"Die Kündigungsquote sank in der Hybridgruppe um ein Drittel ({test}, P = 0,043)."
    assert not lacks_unit(text) and unit_issue(text) is None


def test_every_missing_unit_names_its_values() -> None:
    issue = unit_issue("Die Ausfallrate = 7,2 im Werk A.")
    assert issue is not None and issue.values == ("7,2",)


def test_a_missing_unit_is_settled_by_the_unit_or_by_silence() -> None:
    bare = "Die Ausfallrate lag bei 7,20 im Werk A und 4,80 im Werk B."
    with_unit = "Die Ausfallrate lag bei 7,20 % im Werk A und 4,80 % im Werk B."
    excuse = "Die Studie nennt Ausfallwerte von 7,20 und 4,80, ohne die Einheit anzugeben."
    silent = "Im Werk B fielen weniger Teile aus als im Werk A."
    # No rate word is left in the excuse, so that the rule for rates cannot find it.
    assert unit_issue(excuse) is None

    unknown, known = unit_issue(bare), unit_issue(bare, ["Failures: 7.20% and 4.80%."])
    assert unknown is not None and known is not None
    assert [unknown.settled_by(text) for text in (excuse, silent, with_unit)] == [False, True, False]
    assert [known.settled_by(text) for text in (excuse, silent, with_unit)] == [False, True, True]


def test_only_a_figure_apart_from_the_test_is_a_value() -> None:
    assert not states_value("The drop was significant for night shifts (t(80) = 2.1, P < 0.05).")
    assert not states_value("In the trial of 2024, failures fell by a third.")
    assert states_value("Failures fell for shifts of more than 10 hours (P = 0.02).")


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("Die Ausfallquote lag bei 7,2 % und 4,8 %; die Reduktion betrug 2,4 % bzw. ein Drittel (33 %).", True),
        ("The failure rate was 7.2% and 4.8%; the difference was 2.4%.", True),
        ("The failure rate was 7.2% and 4.8%; the difference was 2.4 percentage points.", False),
        ("The failure rate was 7.2% and 4.8%, and the reduction was 33%.", False),
        ("Die Reduktion von 7,2 % auf 4,8 % war signifikant.", False),
        # Three shares can add up by chance.
        ("In den Werken fielen 10 %, 6 % und 4 % der Teile aus.", False),
    ],
)
def test_a_difference_named_by_a_noun_is_no_percent_change(text: str, wrong: bool) -> None:
    assert (unit_conflict(text) is not None) is wrong


def test_the_values_of_a_named_difference_can_stand_in_the_passage() -> None:
    passage = "The failure rate was 7.2% in plant A and 4.8% in plant B, so the reduction was 2.4%."
    assert unit_conflict("Die Reduktion der Ausfälle betrug 2,4 %.", [passage]) is not None


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        (
            "Accidents fell to 4.80% against 7.20%, a difference of 2.4 percentage points "
            "(t(310) = 2.02; P = 0.043).",
            "Accidents fell to 4.80% against 7.20%.",
        ),
        (
            "Die 35 Crews brauchten 40,5 Minuten mit Kran und 90 Minuten ohne, eine relative "
            "Reduktion um 55 %.",
            "Die 35 Crews brauchten 40,5 Minuten mit Kran und 90 Minuten ohne.",
        ),
        # The group values also settle a change with the wrong unit.
        (
            "Die Quote sank von 7,2 % auf 4,8 % – das entspricht einem Rückgang um 2,4 %.",
            "Die Quote sank von 7,2 % auf 4,8 %.",
        ),
    ],
)
def test_a_change_that_follows_from_the_group_values_is_cut(text: str, kept: str) -> None:
    assert without_restated_change(text) == kept


@pytest.mark.parametrize(
    "text",
    [
        # The figure says something else than the values before it.
        "Accidents fell to 4.8% against 7.2%, a reduction of 21%.",
        "Accidents fell in both harbours, a reduction of 33%.",
        # Doubt about the effect stays next to it.
        "Accidents fell to 4.8% against 7.2%, a reduction of 33% (P = 0.21).",
        "Accidents fell to 4.8% against 7.2%, a reduction of 33% (95% CI −4 to 70).",
        "Accidents fell to 4.8% against 7.2%, a reduction of 33% (not significant).",
        "Accidents fell to 4.8% against 7.2%, a reduction of 33% that was not significant.",
        "Accidents fell to 4.8% against 7.2%, a non-significant reduction of 33%.",
        "Die Quote sank auf 4,8 % statt 7,2 %, eine nicht signifikante Reduktion um 33 %.",
        # The unit of the values is only known from the change.
        "The accident rate was 4.80 against 7.20, a difference of 2.4 percentage points.",
    ],
)
def test_a_change_with_its_own_meaning_stays(text: str) -> None:
    assert without_restated_change(text) == text


@pytest.mark.parametrize(
    "details",
    [
        "p >= 0.1", "P = 0.05", "p < 0.1", "p = 0,21", "p > .05", "P = 0.03; P = 0.3", "t(310) = 0.4",
        "95% CI 0 to 4.8", "95 %-KI: 21–89 %", "95% CI −1 to 6", "P = 0.04; 95% CI 0.1 to 4.7",
        "estimate imprecise", "adjusted estimates inconclusive", "nur in der kleinen Untergruppe",
        "P = 0.04, only among new crews", "one-sided P = 0.04", "P = 0.04 before adjustment",
        "t(310) = 2.02; P = 0.04, unadjusted", "n = 12", "preliminary", "",
    ],
)  # fmt: skip
def test_details_that_may_limit_a_result_keep_the_sentence_whole(details: str) -> None:
    for text in (
        "Die Anteile betrugen 7,2 % und 4,8 %, eine Abnahme von 2,4 Prozentpunkten",
        "The shares were 7.2% and 4.8%, a relative reduction of 33%",
    ):
        assert without_restated_change(f"{text} ({details}).") == f"{text} ({details})."


@pytest.mark.parametrize(
    "ending",
    [
        "an estimated reduction of 33%", "a possible reduction of 33%", "an adjusted reduction of 33%",
        "a reduction of 33% among new crews", "a reduction of 33%, but only in winter",
        "a reduction of up to 33%", "eine vorläufige Abnahme um 33 %", "eine Abnahme um 33 % im Winter",
    ],
)  # fmt: skip
def test_words_that_may_limit_a_change_keep_the_sentence_whole(ending: str) -> None:
    text = f"The shares were 7.2% and 4.8%, {ending}."
    assert without_restated_change(text) == text


@pytest.mark.parametrize(
    "details",
    ["P = 0.043", "p < .001", "P < 0,05", "t(1610) = 2,02; P = 0,043", "F(1, 200) = 9.1, p ≤ 0.01", "z = −2.4; p-value = 0.02"],
)
def test_only_plain_significant_test_statistics_are_cut_with_the_change(details: str) -> None:
    text = f"The shares were 7.2% and 4.8%, a reduction of 2.4 percentage points ({details})."
    assert without_restated_change(text) == "The shares were 7.2% and 4.8%."
