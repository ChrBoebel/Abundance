"""Flag explicit measurement discrepancies in English and German passages."""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

_PERCENTAGE = re.compile(
    r"(?<![\w.,])(?P<value>\d+(?:[.,]\d+)?)[\s‐‑-]*"
    r"(?:(?P<points>(?:percent(?:age)?|%)[\s‐‑-]+points?|prozentpunkt(?:en?)?)\b"
    r"|%|percent\b|prozent\b)"
    r"(?![\s‐‑-]*(?:CI|confidence intervals?|Konfidenzintervall\w*)\b)",
    re.IGNORECASE,
)
# Require a direct assertion. Phrases such as "no evidence of an effect" and
# "keinen signifikanten Effekt" deliberately do not match.
_ZERO_EFFECT = re.compile(
    r"^\s*(?:no effect|kein Effekt)\.?\s*$"
    r"|\b(?:had|has|have|showed|shows?|found|reported|there (?:is|was))\s+"
    r"no\s+(?:effect|impact|difference)\b(?!\s+(?:sizes?|estimates?)\b)"
    r"|\b(?:hat|hatten?|zeigt|zeigten?|fand(?:en)?|ergab(?:en)?|gab|gibt)\s+"
    r"kein(?:en?)?\s+(?:effekt|einfluss|wirkung|unterschied)\b",
    re.IGNORECASE,
)
_NONSIGNIFICANT = re.compile(
    r"\b(?:not\s+(?:statistically\s+)?significant|non[-\s]?significant"
    r"|statistically insignificant|no statistically significant"
    r"|no significant (?:effect|change|impact|difference)s?"
    r"|(?:no|did not reach) statistical significance"
    r"|nicht[\s-]+(?:statistisch\s+)?signifikant(?:e[nmrs]?)?"
    r"|keine statistische Signifikanz|kein(?:e[nmrs]?)? statistisch signifikant\w*"
    r"|kein(?:e[nmrs]?)? signifikant\w* (?:Effekt|Einfluss|Wirkung|Unterschied))\b",
    re.IGNORECASE,
)
# Bare rates (e.g. success rates) and unqualified "longer" need not refer
# to speed and duration. Require a direct change phrase around the percentage.
_DURATION = r"(?:(?:(?:task )?completion )?time|duration|(?:bearbeitungs|arbeits|lauf)?zeit|dauer)"
_SPEED = (
    r"(?:speed|throughput|(?:processing|work) rate"
    r"|(?:bearbeitungs|arbeits)?geschwindigkeit|tempo|durchsatz)"
)
_METRIC = rf"(?:{_DURATION}|{_SPEED})"
_SPEED_COMPARISON = r"(?:faster|slower|schneller|langsamer|speedup)"
_DURATION_COMPARISON = r"(?:longer|shorter|länger|kürzer)"
_CHANGE = r"(?:increase|decrease|reduction)"
_DIRECT_CHANGE = re.compile(
    rf"% {_SPEED_COMPARISON}\b"
    rf"|\b(?:took|lasted|dauerten?|brauchten?|benötigten?) % {_DURATION_COMPARISON}\b"
    rf"|\b{_DURATION} (?:was|war(?: um)?) % {_DURATION_COMPARISON}\b"
    rf"|% (?:less|more|shorter|longer|weniger|mehr|kürzere|längere) {_DURATION}\b"
    rf"|% (?:higher|lower|höhere|niedrigere) {_SPEED}\b"
    rf"|% (?:{_CHANGE} in {_METRIC}|{_METRIC} {_CHANGE})\b"
    rf"|\b{_METRIC} (?:{_CHANGE} of|(?:increased|decreased|was reduced|fell|rose) by) %"
    rf"|\b(?:increased|decreased|reduced) {_METRIC} by %"
    rf"|\b{_METRIC} (?:stieg|sank|(?:erhöhte|verkürzte|verlängerte) sich) um %"
    rf"|\b(?:verkürzung|steigerung|verringerung) der {_METRIC} um %"
    r"|\b(?:zeitersparnis|geschwindigkeitssteigerung) von %"
)
_UNCLEAR_CHANGE = re.compile(
    r"\b(?:no|not|never|neither|without|cannot|nicht|nie|weder|ohne|kein\w*"
    r"|\w*signifi\w*|ci|confidence|konfidenz\w*)\b|n['’]t\b|\bp *[=<>]"
    r"|(?:\b(?:to|than|at least|at most|bis(?: zu)?|als|mindestens|höchstens)|[-–—−+<>≤≥]) *%"
)


def _units(text: str) -> dict[Decimal, set[str]]:
    units: dict[Decimal, set[str]] = {}
    for match in _PERCENTAGE.finditer(text):
        value = Decimal(match["value"].replace(",", "."))
        units.setdefault(value, set()).add("points" if match["points"] else "percent")
    return units


def _unit_conflict(claimed: dict[Decimal, set[str]], passage: str) -> bool:
    observed = _units(passage)
    # A passage can give both units. Only flag unambiguous mismatches.
    return any(
        claimed[n].isdisjoint(observed[n]) for n in claimed.keys() & observed.keys()
    )


def _percentage_change(text: str) -> tuple[Decimal, str] | None:
    # Do not assign a percentage to a metric by proximity in mixed results.
    matches = list(_PERCENTAGE.finditer(text))
    if len(matches) != 1 or matches[0]["points"]:
        return None
    match = matches[0]
    value = Decimal(match["value"].replace(",", "."))
    phrase = text[: match.start()] + "%" + text[match.end() :]
    phrase = " ".join(phrase.casefold().split())
    if not value or phrase.count("%") != 1 or _UNCLEAR_CHANGE.search(phrase):
        return None
    if not _DIRECT_CHANGE.search(phrase):
        return None
    duration = re.search(
        rf"\b(?:{_DURATION}|{_DURATION_COMPARISON}|zeitersparnis)\b", phrase
    )
    speed = re.search(
        rf"\b(?:{_SPEED}|{_SPEED_COMPARISON}|geschwindigkeitssteigerung)\b", phrase
    )
    if bool(duration) == bool(speed):
        return None
    return value, "duration" if duration else "speed"


def measurement_cautions(
    statement: str,
    passages: Sequence[str],
    *,
    german: bool = False,
    check_original: bool = False,
) -> list[str]:
    """Compare explicit wording and optionally flag unconfirmed provenance in reports."""
    notes = []
    claimed = _units(statement)
    if claimed and any(_unit_conflict(claimed, passage) for passage in passages):
        notes.append(
            "Eine Quelle nennt denselben Zahlenwert in einer anderen Einheit. "
            "Im Original prüfen, ob Prozent oder Prozentpunkte gemeint sind."
            if german
            else "A cited passage uses a different unit for the same number. "
            "Check whether the original reports percent or percentage points."
        )
    elif claimed and check_original:
        notes.append(
            "Für diese Angabe ist keine Primärquelle bestätigt. "
            "Im Original prüfen, ob Prozent oder Prozentpunkte gemeint sind."
            if german
            else "No primary source has been established for this figure. "
            "Check whether the original reports percent or percentage points."
        )
    if claimed and (change := _percentage_change(statement)):
        value, basis = change
        observed = {
            other[1]
            for passage in passages
            if (other := _percentage_change(passage)) and other[0] == value
        }
        if observed and basis not in observed:
            notes.append(
                "Aussage und Quelle beziehen denselben Prozentwert einmal auf die "
                "Dauer und einmal auf die Geschwindigkeit. Bezugsgröße im Original prüfen."
                if german
                else "The claim and cited passage use the same percentage for changes in "
                "duration and speed. Check which measure the original reports."
            )
    if _ZERO_EFFECT.search(statement) and any(
        _NONSIGNIFICANT.search(p) for p in passages
    ):
        notes.append(
            "Fehlende statistische Signifikanz beweist nicht, dass der Effekt null ist."
            if german
            else "A lack of statistical significance does not establish a zero effect."
        )
    return notes
