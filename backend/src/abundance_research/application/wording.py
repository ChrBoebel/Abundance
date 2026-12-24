"""Find wording that says more than the text of a source, without a model."""

from __future__ import annotations

import re
from collections.abc import Sequence

_END = r"(?:e[nmrs]?)?"
_NO_MEDIUM = r"(?![\s-]+(?:text|article|paper|pdf|version|issue|access|sample|model|dataset|data)\b)"
_COMPLETE_SOURCE = (
    rf"\bfull\b(?!-|\s+time){_NO_MEDIUM}|\bcomplete\b{_NO_MEDIUM}|\bentire\b{_NO_MEDIUM}"
    r"|\b(?:fully|completely|entirely|exclusively|solely|purely)\b|\b100\s*(?:%|percent|prozent)"
    r"|\b(?:five|5|fünf|all|every|alle\w*|jede\w*)\s+(?:work(?:ing|day)?\s*|arbeits)?(?:days?|tag\w*)\b"
    r"|\b(?:vollständig|komplett|gänzlich|ausschließlich|rein)" + _END + r"\b"
)
# Each qualifier needs an equivalent in the source. It may use the other language.
_QUALIFIERS = tuple(
    (re.compile(rf"\b(?:{claim})", re.IGNORECASE), re.compile(source, re.IGNORECASE))
    for claim, source in (
        (
            rf"(?:(?:vollständig|komplett|gänzlich|rein){_END}|fully|completely|entirely|purely)\b\s+",
            _COMPLETE_SOURCE,
        ),
        (
            rf"(?:ausschließlich{_END}|exclusively|solely)\b\s+",
            _COMPLETE_SOURCE + r"|\b(?:only|alone|nur|lediglich)\b",
        ),
        (
            r"(?:vollzeit-(?!besch|mitarb|angest|arbeitn|stell|kr[aä]ft|äquiv)|ganztägig"
            + _END
            + r"\b\s+|full-time\s+(?!employ|work(?:er|force)|staff|job|position|equiv|student))",
            r"\bfull[\s-]time\b(?!\s+(?:employ|worker|staff|job|position|equiv|student))"
            r"|\bvollzeit\b|\bganztägig|\b(?:five|5|fünf)\s+(?:days?|tage)\b",
        ),
        (
            rf"(?:(?:dauerhaft|langfristig|permanent){_END}|permanently|lasting|long-term)\b\s+",
            r"\b(?:permanent|lasting|persist|sustain|dauerhaft|langfrist|anhaltend|nachhaltig)"
            r"|\blong[\s-](?:term|run)\b|\byears?\s+(?:later|after)\b",
        ),
        (
            rf"(?:(?:statistisch\s+)?signifikant{_END}|(?:statistically\s+)?significant(?:ly)?)\b\s+",
            r"signifi[ck]an|\bp\s*[<=>≤]|\bconfidence interval|konfidenzintervall|\bCI\b"
            r"|\bat the \d+\s*(?:%|percent)",
        ),
    )
)
_NEGATED = re.compile(
    r"\b(?:nicht|kein\w*|ohne|nie|weder|not|no|never|without|nor|neither)\b[^.;,]{0,25}$|n['’]t\s[^.;,]{0,25}$",
    re.IGNORECASE,
)
_JOINED = re.compile(r"(?:und|oder|bzw|and|or|to|bis)\b|\W", re.IGNORECASE)
# Only for these languages is a missing equivalent a sign.
_KNOWN_LANGUAGE = re.compile(r"\b(?:the|and|of|und|der|die)\b", re.IGNORECASE)


def without_unstated_scope(statement: str, source: str) -> str:
    """Remove a qualifier such as `fully` that the source text never uses.

    Removing it makes the sentence weaker and adds nothing. Where removal could
    turn or break the sentence, for example after a negation, it stays.
    """
    if not _KNOWN_LANGUAGE.search(source):
        return statement
    text = statement
    for claimed, stated in _QUALIFIERS:
        if stated.search(source):
            continue
        for match in reversed(list(claimed.finditer(text))):
            before, after = text[: match.start()], text[match.end() :]
            if not after or _JOINED.match(after) or _NEGATED.search(before):
                continue
            if not before.strip() or before.rstrip().endswith((".", "!", "?", ":")):
                after = after[0].upper() + after[1:]
            if re.match(r"[^aeiouAEIOU\W]", after):
                before = re.sub(r"\b([Aa])n(\s+)$", r"\1\2", before)
            text = before + after
    return text


# A sentence that denies an effect without naming how that was established.
_NO_EFFECT = re.compile(
    r"\bkein(?:e[nr]?)?\s+(?:\w+\s+)?(?:effekt|einfluss|auswirkung|wirkung|unterschied)\w*"
    r"|\bnicht\s+(?:\w+\s+)?(?:beeinfluss|veränder|beeinträchtig|verschlechter)\w*"
    r"|\b(?:beeinfluss|veränder|beeinträchtig|verschlechter)\w*\s+(?:[^\s.;,]+\s+){1,6}nicht\b"
    r"|\bno\s+(?:\w+\s+)?(?:effect|impact|influence|difference|change)s?\b"
    r"|\b(?:not|n['’]t)\s+(?:\w+\s+)?(?:affect|influence|change|damage|harm|alter)\w*"
    r"|\bunaffected\b|\bunverändert\b",
    re.IGNORECASE,
)
_EQUIVALENCE = re.compile(
    r"\bequivalence\s+(?:test|margin|bound)|\btost\b|\bnon-?inferior|äquivalenztest|äquivalenzgrenz|nichtunterlegen",
    re.IGNORECASE,
)
_BOUNDS = re.compile(r"\b(?:margin|bounds?|grenze\w*|within|innerhalb|höchstens|at most)\b", re.IGNORECASE)


def null_effect_note(statement: str, passages: Sequence[str], *, german: bool) -> str | None:
    """Explain what an equivalence test shows if a claim reads as `no effect at all`."""
    if not _NO_EFFECT.search(statement) or _BOUNDS.search(statement):
        return None
    if not any(_EQUIVALENCE.search(text) for text in (statement, *passages)):
        return None
    return (
        "Ein Äquivalenztest spricht gegen Effekte oberhalb einer festgelegten Grenze. "
        "Er beweist nicht, dass die Wirkung genau null ist."
        if german
        else "An equivalence test speaks against effects beyond a set margin. "
        "It does not prove that the effect is exactly zero."
    )
