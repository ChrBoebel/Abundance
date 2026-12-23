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
    if _ZERO_EFFECT.search(statement) and any(
        _NONSIGNIFICANT.search(p) for p in passages
    ):
        notes.append(
            "Fehlende statistische Signifikanz beweist nicht, dass der Effekt null ist."
            if german
            else "A lack of statistical significance does not establish a zero effect."
        )
    return notes
