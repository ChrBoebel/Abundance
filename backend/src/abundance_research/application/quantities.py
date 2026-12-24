"""Check units of rates and changes by their wording and their arithmetic."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

_RATE = re.compile(
    r"\b(?:rates?|shares?|proportions?|percentages?|\w+(?:quote|rate|anteil)(?:n|en|s|e)?|quoten?|raten?"
    r"|anteile?"
    # These outcomes are shares even if no word such as `rate` follows.
    r"|attrition|churn|prevalence|incidence|mortality|unemployment|fluktuation|abwanderung"
    r"|prävalenz|inzidenz|sterblichkeit|mortalität|arbeitslosigkeit)\b",
    re.IGNORECASE,
)
_NOT_A_RATE = {
    "accurate", "adequate", "concentrate", "corporate", "demonstrate", "elaborate", "generate",
    "illustrate", "integrate", "moderate", "operate", "separate",
}  # fmt: skip
# These quantities have no unit.
_UNITLESS = re.compile(
    r"\b(?:ratios?|odds|hazard|exchange|learning)\b|verhältnis|wechselkurs|lernrate", re.IGNORECASE
)
_NUMBER = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)*(?![\d.,]*\d)")
_DECIMAL = re.compile(r"\d+[.,]\d{1,2}|\d+\.\d+")
_UNIT = re.compile(
    r"\s*(?:%|‰|percent|per\s?cent|prozent|points?\b|punkt|pp\b|(?:[^\W\d]+\s+){0,2}(?:per|pro|je)\b|in\s+\d|of\s+\d|von\s+\d"
    r"|times\b|fold\b|-fold\b|-fach|mal\b)",
    re.IGNORECASE,
)
# A test statistic can name its degrees of freedom, as in `t(1610) = 2.02`.
_STATISTIC = re.compile(
    r"(?:\b[a-zβχ]{1,3}[²2]?\s*(?:\([^()]{0,30}\)\s*)?[=<>≤≥]\s*[-−–]?\s*|\b(?:CI|KI)\b[^.;]{0,20})$",
    re.IGNORECASE,
)
_FREEDOM = re.compile(r"\([^()]{0,30}\)(?=\s*[=<>≤≥])")
_NEAR = 100
_THOUSANDS = r"[1-9]\d{0,2}(?:[.,]\d{3})+"


def _uncovered(text: str) -> list[re.Match[str]]:
    """Return the numbers without a unit. In `7.2 and 4.8 percent` it covers both."""
    numbers = list(_NUMBER.finditer(text))
    covered = [
        bool(_UNIT.match(text, m.end()) or _NO_LEVEL_AFTER.match(text, m.end())) for m in numbers
    ]
    for index in range(len(numbers) - 2, -1, -1):
        between = text[numbers[index].end() : numbers[index + 1].start()]
        if covered[index + 1] and len(between) <= 45 and not re.search(r"[,;.]", between):
            covered[index] = True
    return [number for number, known in zip(numbers, covered, strict=True) if not known]


def _bare_values(text: str) -> list[str]:
    """Return the values of a rate that the sentence gives without a unit.

    Only decimals count. A whole number after a rate is usually a year, a sample
    size or a duration.
    """
    rates = [m.end() for m in _RATE.finditer(text) if m[0].casefold() not in _NOT_A_RATE]
    if not rates or _UNITLESS.search(text):
        return []
    bare = [
        number
        for number in _uncovered(text)
        if _DECIMAL.fullmatch(number[0])
        # `100.000` is a count in German.
        and not re.fullmatch(_THOUSANDS, number[0])
        and float(number[0].replace(",", ".")) >= 1
        and not _STATISTIC.search(text[: number.start()])
    ]
    if not any(0 <= number.start() - end <= _NEAR for number in bare for end in rates):
        return []
    return list(dict.fromkeys(number[0] for number in bare))


def lacks_unit(text: str) -> bool:
    """Tell whether a sentence states a rate as a bare decimal number."""
    return bool(_bare_values(text))


def states_value(text: str) -> bool:
    """Tell whether a sentence gives any figure besides test statistics and years."""
    plain = _FREEDOM.sub("", text)
    return any(
        not _NO_LEVEL_BEFORE.search(plain[: m.start()]) and not re.fullmatch(r"(?:19|20)\d\d", m[0])
        for m in _NUMBER.finditer(plain)
    )


# Words such as `um` or `lower` turn a percentage from a level into a change.
_APPROX = r"(?:etwa|rund|circa|ca\.|knapp|fast|about|around|approximately|roughly|nearly|some)?\s*"
_CHANGE_NOUN = (
    r"(?:reduction|decrease|increase|drop|decline|rise|fall|growth|difference|gap|change"
    r"|reduktion|rückgang|senkung|abnahme|verringerung|minderung|anstieg|zunahme|steigerung"
    r"|erhöhung|differenz|unterschied|abstand)"
)
_CHANGE_BEFORE = re.compile(
    rf"(?:\b(?:um|by)\s+{_APPROX}|\b{_CHANGE_NOUN}s?\s+(?:of|von|um)\s+{_APPROX}"
    # `um ein Drittel (33 %)`
    r"|\b(?:um|by)\s+(?:[^\W\d]+[\s-]+){1,2}\(\s*)$",
    re.IGNORECASE,
)
_CHANGE_AFTER = re.compile(
    rf"[\s-]*(?:lower|higher|less|more|fewer|smaller|larger|greater|{_CHANGE_NOUN}"
    r"|niedriger|höher|geringer|weniger|mehr|kleiner|größer)",
    re.IGNORECASE,
)
_QUANTITY = re.compile(
    r"(?<![\w.,])(?P<value>\d+(?:[.,]\d+)?)(?![.,]?\d)"
    r"(?:[\s‐‑-]*(?:(?P<points>(?:percent(?:age)?|%)[\s‐‑-]+points?\b|prozentpunkt\w*|pp\b)"
    r"|(?P<percent>%|percent\b|per\s+cent\b|prozent\b)))?",
    re.IGNORECASE,
)
# Test statistics, intervals and spreads are no group values.
_NO_LEVEL_BEFORE = re.compile(
    r"(?:[=<>≤≥±$€£]\s*|\b(?:CI|KI|\w*konfidenzintervall\w*|confidence\s+interval)\b[^.;)]{0,30}"
    r"|\b(?:SD|SE|s\.e\.m?\.?)\W{0,3})$",
    re.IGNORECASE,
)
_NO_LEVEL_AFTER = re.compile(
    r"[\s-]*(?:CI|KI|\w*konfidenzintervall|confidence|SD|SE|standard"
    r"|seconds?|minutes?|hours?|days?|weeks?|months?|years?|sekunden?|minuten?|stunden?|tagen?"
    r"|wochen?|monaten?|jahren?|points?|punkten?|euros?|dollars?|million\w*|billion\w*|mio|mrd)\b"
    r"|\s*[€$£]",
    re.IGNORECASE,
)
# `the reduction was 2.4%` names a change without `by` or `of`. The arithmetic decides.
_NAMED_CHANGE = re.compile(
    rf"\b\w*{_CHANGE_NOUN}\w{{0,3}}\b(?!\s+(?:from|von|between|zwischen)\b)[^\d.;:!?]{{1,40}}$",
    re.IGNORECASE,
)
_RANGE = re.compile(r"\s*(?:[-–—]|bis(?:\s+zu)?)\s*", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<!\bvs)[.!?]\s+(?=[A-ZÄÖÜ])|\n\s*\n")
_MAX_PAIR_DISTANCE = 120


@dataclass(frozen=True, slots=True)
class _Quantity:
    """A reported number with the interval that its rounding leaves open."""

    text: str
    start: int
    end: int
    points: bool = False

    @property
    def value(self) -> float:
        return float(self.text.replace(",", "."))

    @property
    def slack(self) -> float:
        _, _, decimals = self.text.replace(",", ".").partition(".")
        return 0.5 * 10 ** -len(decimals)


@dataclass(frozen=True, slots=True)
class UnitConflict:
    """A change whose unit contradicts the values that the same text reports."""

    change: str
    points: bool
    values: tuple[str, str]

    def explain(self, *, german: bool) -> str:
        """State the arithmetic without adding a number of our own."""
        first, second = self.values
        if self.points:
            return (
                f"{self.change} Prozentpunkte passen nur als relative Änderung zu den Werten "
                f"{first} und {second}, nicht als ihre Differenz."
                if german
                else f"{self.change} percentage points only fit the values {first} and {second} "
                "as a relative change, not as their difference."
            )
        return (
            f"{self.change} % passen nur als Differenz zu den Werten {first} und {second}, nicht "
            "als relative Änderung. Bei Anteilen wären es Prozentpunkte."
            if german
            else f"{self.change}% only fits the values {first} and {second} as their difference, "
            "not as a relative change. For shares, the unit would be percentage points."
        )


def _quantities(text: str) -> tuple[list[_Quantity], list[_Quantity]]:
    """Separate reported changes from the levels of the compared groups."""
    changes: list[_Quantity] = []
    levels: list[_Quantity] = []
    changed_until = -1
    for match in _QUANTITY.finditer(text):
        if changed_until >= 0 and _RANGE.fullmatch(text, changed_until, match.start()):
            # `by 8%–19%` is one range. It fits no single difference or ratio.
            if changes and changes[-1].end == changed_until:
                changes.pop()
            changed_until = match.end()
            continue
        before, after = text[max(0, match.start() - 60) : match.start()], text[match.end() :][:40]
        item = _Quantity(match["value"], match.start(), match.end(), bool(match["points"]))
        unit = match["percent"] or match["points"]
        if _CHANGE_BEFORE.search(before) or (unit and _CHANGE_AFTER.match(after)):
            changed_until = match.end()
            if unit:
                changes.append(item)
        elif (
            not match["points"]
            and (unit or _DECIMAL.fullmatch(match["value"]))
            and item.value <= 100
            and not re.fullmatch(_THOUSANDS, match["value"])
            and not _NO_LEVEL_BEFORE.search(before)
            and not _NO_LEVEL_AFTER.match(after)
        ):
            levels.append(item)
    return changes, levels


def _is_difference(change: _Quantity, first: _Quantity, second: _Quantity) -> bool:
    slack = change.slack + first.slack + second.slack + 1e-9
    return abs(abs(first.value - second.value) - change.value) <= slack


def _is_relative(change: _Quantity, first: _Quantity, second: _Quantity) -> bool:
    """Accept either group as the base and every value that rounds to the text."""
    gap, slack = abs(first.value - second.value), first.slack + second.slack
    for base in (first, second):
        low = 100 * max(0.0, gap - slack) / (base.value + base.slack)
        high = 100 * (gap + slack) / max(base.value - base.slack, 1e-9)
        if low - change.slack - 1e-9 <= change.value <= high + change.slack + 1e-9:
            return True
    return False


def _named_changes(text: str, levels: Sequence[_Quantity]) -> list[_Quantity]:
    """Return percentages that a noun such as `reduction` introduces as a change."""
    return [
        item
        for item in levels
        if re.search(r"%|percent|per\s+cent|prozent", text[item.start : item.end], re.IGNORECASE)
        and _NAMED_CHANGE.search(text[max(0, item.start - 60) : item.start])
    ]


def _conflicts(text: str) -> list[UnitConflict]:
    changes, levels = _quantities(text)
    for named in _named_changes(text, levels):
        others = [item for item in levels if item is not named]
        # Three shares can add up by chance. So the noun and the difference are both needed.
        for pair in pairwise(others):
            if (
                pair[0].value != pair[1].value
                and _is_difference(named, *pair)
                and not _is_relative(named, *pair)
            ):
                return [UnitConflict(named.text, False, (pair[0].text, pair[1].text))]
    pairs = [
        (first, second)
        for first, second in pairwise(levels)
        if first.value != second.value and second.start - first.end <= _MAX_PAIR_DISTANCE
    ]
    found = []
    for change in changes:
        fits, other = (
            (_is_difference, _is_relative) if change.points else (_is_relative, _is_difference)
        )
        if any(fits(change, *pair) for pair in pairs):
            continue
        match = next((pair for pair in pairs if other(change, *pair)), None)
        if match:
            found.append(
                UnitConflict(change.text, change.points, (match[0].text, match[1].text))
            )
    return found


# Only words that add nothing. `An estimated reduction` or `a reduction among crane crews`
# says something of its own, so any other word keeps the sentence as it is.
_RESTATED = re.compile(
    r"(?:\s*[,;]|\s+[–—-])\s+(?:(?:was|das|which|this|also|entspricht|ist|is|means|equals|represents)\s+){0,3}"
    r"(?:eine[rmn]?|ein|an?|the|die|der)\s+"
    r"(?:(?:relativen?|absolut(?:en?|er)|relative[rs]|absolute|entsprechenden?|corresponding)\s+)?"
    rf"{_CHANGE_NOUN}\w{{0,3}}\s+(?:of|von|um)\s+{_APPROX}(?=\d)",
    re.IGNORECASE,
)
_REMAINDER = re.compile(r"\s*(?:\((?P<details>(?:[^()]|\([^()]*\))*)\))?\s*\.?\s*")
_P_VALUE = r"p(?:[\s-](?:value|wert))?\s*(?P<sign>[<=≤])\s*(?P<value>0?[.,]\d+)"
_TEST = r"(?:[tzF]|χ[²2]?|chi[²2])\s*(?:\([\d.,;\s]+\))?\s*=\s*[-−–]?\d+(?:[.,]\d+)?"
_DETAIL = re.compile(rf"\s*(?:{_P_VALUE}|{_TEST})\s*(?:[;,]\s+|$)", re.IGNORECASE)


def _is_dispensable(details: str | None) -> bool:
    """Accept only test statistics that come with a P value clearly below 0.05.

    Everything else may limit the result, such as an interval, a subgroup or a remark on
    precision. No list of such limits is complete, so only this known form can be cut.
    """
    if details is None:
        return True
    position, significant = 0, False
    while position < len(details):
        item = _DETAIL.match(details, position)
        if item is None:
            return False
        if item["value"]:
            value = float(item["value"].replace(",", "."))
            if value > 0.05 or (value == 0.05 and item["sign"] != "<"):
                return False
            significant = True
        position = item.end()
    return significant


def without_restated_change(statement: str) -> str:
    """Cut a trailing `, a reduction of 55%` that follows from the group values before it.

    Two versions of one effect in a sentence must both be in the passage, and the second
    tells a reader nothing new. The arithmetic decides, and nothing is rewritten. If the
    end of the sentence holds anything beyond the change itself, the sentence stays whole.
    """
    for match in _RESTATED.finditer(statement):
        head, rest = statement[: match.start()], statement[match.end() :]
        change = _QUANTITY.match(rest)
        if change is None or not (change["points"] or change["percent"]):
            continue
        tail = _REMAINDER.fullmatch(rest, change.end())
        if tail is None or not _is_dispensable(tail["details"]):
            continue
        item = _Quantity(change["value"], 0, 0, bool(change["points"]))
        values = [
            _Quantity(m["value"], m.start(), m.end())
            for m in _QUANTITY.finditer(head)
            if not m["points"] and not _NO_LEVEL_BEFORE.search(head[: m.start()])
        ]
        follows = any(
            first.value != second.value
            and (_is_difference(item, first, second) or (not item.points and _is_relative(item, first, second)))
            for first, second in pairwise(values)
        )
        if follows and not lacks_unit(head):
            return f"{head.rstrip()}."
    return statement


def unit_conflict(statement: str, passages: Sequence[str] = ()) -> UnitConflict | None:
    """Find a change in percent that is really a difference of two shares, or the reverse.

    A source can make this mistake itself, so agreement with it proves nothing. The
    values come from the statement or from a passage sentence that reports the same
    change. If they fit neither or both readings, there is no conflict to report.
    """
    if own := _conflicts(statement):
        return own[0]
    changes, levels = _quantities(statement)
    claimed = {
        (item.value, item.points) for item in [*changes, *_named_changes(statement, levels)]
    }
    if not claimed:
        return None
    for passage in passages:
        for sentence in _SENTENCE_END.split(passage):
            for conflict in _conflicts(sentence):
                if (float(conflict.change.replace(",", ".")), conflict.points) in claimed:
                    return conflict
    return None


@dataclass(frozen=True, slots=True)
class MissingUnit:
    """Values of a rate without a unit, and whether the source gives it elsewhere."""

    values: tuple[str, ...]
    percent_in_source: bool

    def explain(self, *, german: bool) -> str:
        """Name the values and only a unit that the source itself states."""
        joined = (" und " if german else " and ").join(self.values)
        if german:
            return f"Bei {joined} fehlt die Einheit." + (
                " Die Quelle nennt diese Werte an anderer Stelle in Prozent."
                if self.percent_in_source
                else " Im Original prüfen, worauf sich die Werte beziehen."
            )
        return f"The unit of {joined} is missing." + (
            " The source states these values in percent elsewhere."
            if self.percent_in_source
            else " Check in the original what the values refer to."
        )

    def settled_by(self, statement: str) -> bool:
        """Tell whether a new wording gives the unit of the source or no such value.

        To write that the unit is unknown would turn our own gap into a result.
        """
        values = {float(value.replace(",", ".")) for value in self.values}
        if self.percent_in_source:
            left = [number[0] for number in _uncovered(statement)]
        else:
            left = [number[0] for number in _NUMBER.finditer(statement)]
        return not any(values & _forms(number) for number in left)


def unit_issue(statement: str, passages: Sequence[str] = ()) -> UnitConflict | MissingUnit | None:
    """Return a wrong or missing unit of a rate, in this order."""
    if conflict := unit_conflict(statement, passages):
        return conflict
    values = _bare_values(statement)
    if not values:
        return None
    percent = {
        float(match["value"].replace(",", "."))
        for passage in passages
        for match in _QUANTITY.finditer(passage)
        if match["percent"]
    }
    return MissingUnit(
        tuple(values), {float(value.replace(",", ".")) for value in values} <= percent
    )


def _forms(number: str) -> set[float]:
    """Read `1,612` both as a count and as a decimal number."""
    forms = set()
    if re.fullmatch(_THOUSANDS, number):
        forms.add(float(re.sub(r"[.,]", "", number)))
    if len(re.findall(r"[.,]", number)) < 2:
        forms.add(float(number.replace(",", ".")))
    return forms


def foreign_numbers(text: str, *sources: str) -> list[str]:
    """Return the numbers of a text that no source text states."""
    known = {f for source in sources for m in _NUMBER.finditer(source) for f in _forms(m[0])}
    found = (match[0] for match in _NUMBER.finditer(text))
    return list(dict.fromkeys(number for number in found if not _forms(number) & known))


def adds_number(text: str, *sources: str) -> bool:
    """Tell whether a new wording holds a number that no source text states."""
    return bool(foreign_numbers(text, *sources))


def keeps_core(new: str, old: str, passage: str) -> bool:
    """Tell whether a shorter wording still has every figure that the passage backs."""
    extra = set(foreign_numbers(old, passage))
    core = [m[0] for m in _NUMBER.finditer(old) if m[0] not in extra]
    return not foreign_numbers(" ".join(core), new) and not foreign_numbers(new, passage)
