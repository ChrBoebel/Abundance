"""Find wording that says more than the text of a source, without a model."""

from __future__ import annotations

import re
from collections.abc import Sequence

from abundance_research.domain import Claim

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


_FUNCTION_WORDS = {
    "de": frozenset(
        "der die das den dem des ein eine einen einem einer und oder nicht mit bei von vom zum zur auf"
        " für ist sind war waren wurde wurden im sich als nach durch dass wie werden wird hat haben"
        " keine kein über unter zwischen welche welcher gegenüber auch aus eines ohne".split()
    ),
    "en": frozenset(
        "the of and or not with by from to for is are was were has have had that this these than"
        " on at as it its be been which who their when while did does do how what no an into"
        " between after before".split()
    ),
}
_LANGUAGE_NAMES = {"de": "German", "en": "English"}
_QUOTATION = re.compile(r"[„“”\"«»][^„“”\"«»]{3,300}[“”\"«»]")


def language_of(text: str) -> str | None:
    """Tell German from English by function words, or None if that is not clear.

    Titles in quotation marks keep the language of the source and do not count.
    """
    words = re.findall(r"[^\W\d_]+", _QUOTATION.sub(" ", text).casefold())
    counts = {code: sum(word in known for word in words) for code, known in _FUNCTION_WORDS.items()}
    [(best, most), (_, other)] = sorted(counts.items(), key=lambda item: -item[1])
    return best if most >= 2 and most >= 2 * other + 1 else None


def is_other_language(text: str, language: str | None) -> bool:
    """Tell whether a text is clearly in the other language than the requested one."""
    wanted = (language or "").casefold().split("-")[0]
    found = language_of(text)
    return wanted in _FUNCTION_WORDS and found is not None and found != wanted


def language_name(language: str | None) -> str | None:
    """Name a language for a prompt. A bare code is easy to overlook."""
    return _LANGUAGE_NAMES.get((language or "").casefold().split("-")[0], language)


_LABEL = r"[CFQP]\d{1,2}"
_LEADING_LABEL = re.compile(rf"^\s*[(\[]?(?P<label>{_LABEL})[)\]]?\s*[:.–—-]\s+")
_BRACKETED_LABELS = re.compile(rf"\s*[(\[](?P<labels>{_LABEL}(?:\s*[,;]\s*{_LABEL})*)[)\]]")
_ANY_LABEL = re.compile(rf"(?<![\w-]){_LABEL}(?![\w-])")


def without_labels(text: str, source: str) -> str | None:
    """Remove labels of a prompt, such as `C2:`, that no source text contains.

    Return None if one remains inside the sentence, where removal would break it.
    """
    known = set(_ANY_LABEL.findall(source))
    match = _LEADING_LABEL.match(text)
    if match and match["label"] not in known:
        text = text[match.end() :]
    text = _BRACKETED_LABELS.sub(
        lambda found: found[0] if known & set(_ANY_LABEL.findall(found["labels"])) else "", text
    )
    return None if set(_ANY_LABEL.findall(text)) - known else text.strip()


# A title that cites an author with a year belongs to a page about that work.
_CITED_IN_TITLE = re.compile(
    r"\b[A-ZÀ-Þ][\w'’-]+(?:\s+et\s+al\.?|(?:,\s*[A-ZÀ-Þ][\w'’-]+)*,?\s+(?:and|und|&)\s+[A-ZÀ-Þ][\w'’-]+)?"
    r",?\s*\((?:19|20)\d\d[a-z]?\)"
)


def cites_a_work(title: str) -> bool:
    """Tell whether a title names another work as in `Smith and Jones (2004)`."""
    return bool(_CITED_IN_TITLE.search(title))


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
_EQUIVALENCE_TEST = re.compile(r"\bequivalence\s+test|\btost\b|äquivalenztest", re.IGNORECASE)
# Here the test itself is the subject that reports the result. A test that was only
# planned, failed or ran elsewhere in the study does not match.
_TEST_REPORTS = re.compile(
    r"(?:\bequivalence\s+tests?|\btost)\s+(?:showed|shows?|found|indicated?|confirmed|demonstrated)\s+(?:that|no)\b"
    r"|äquivalenztests?\s+(?:zeig(?:t|te|ten|en)|erg(?:ab|aben|ibt|eben)|bestätig(?:t|te|ten|en)|belegt?e?n?)"
    r"(?:,\s+dass|\s+kein\w*)\b",
    re.IGNORECASE,
)
# Neither a missing significance nor a one-sided test is a test of equivalence.
_OTHER_TEST = re.compile(r"signifi|non[\s-]?inferior|nicht[\s-]?unterlegen", re.IGNORECASE)
_SEVERAL_SENTENCES = re.compile(r"[.!?]\s+\S")
_BOUNDS = re.compile(r"\b(?:margin|bounds?|grenze\w*|within|innerhalb|höchstens|at most)\b", re.IGNORECASE)


def _reports_equivalence_test(passage: str) -> bool:
    """Tell whether the whole passage is the null result of an equivalence test.

    With a second sentence, a claim could rest on that one and on another outcome.
    """
    return bool(
        _TEST_REPORTS.search(passage)
        and _NO_EFFECT.search(passage)
        and not _OTHER_TEST.search(passage)
        and not _SEVERAL_SENTENCES.search(passage)
    )


def null_effect_note(statement: str, passages: Sequence[str], *, german: bool) -> str | None:
    """Explain equivalence tests if a claim based on one reads as `no effect at all`.

    `passages` are the cited quotes of the claim and never the text around them. The
    note says what such a test can show, not that one was passed.
    """
    if (
        not _NO_EFFECT.search(statement)
        or _BOUNDS.search(statement)
        or _OTHER_TEST.search(statement)
    ):
        return None
    if not _EQUIVALENCE_TEST.search(statement) and not any(map(_reports_equivalence_test, passages)):
        return None
    return (
        "Zur Einordnung: Ein Äquivalenztest prüft, ob eine Wirkung innerhalb festgelegter Grenzen "
        "liegt. Auch ein erfolgreicher Test würde nicht zeigen, dass sie genau null ist."
        if german
        else "For context: An equivalence test checks whether an effect lies within set margins. "
        "Even a successful test would not show that it is exactly zero."
    )


def explain_equivalence(
    parts: Sequence[tuple[str, Sequence[Claim]]], *, german: bool
) -> list[str]:
    """Add the note of a claim to the first summary text that cites such a claim.

    Each text comes with its confirmed claims. The condition is the same as for the
    note on the claim itself, and the verified statement stays as it was checked.
    """
    texts = [text for text, _ in parts]
    for place, (text, claims) in enumerate(parts):
        for claim in claims:
            if note := null_effect_note(claim.statement, [*claim.quotes.values()], german=german):
                texts[place] = f"{text} {note}"
                return texts
    return texts


# German notes sometimes use the English name of an input field. It stands for the
# passage that was read. The whole source may well contain what the passage lacks.
_FINDING_TERMS = tuple(
    (re.compile(rf"\b{term}(?![\w-])"), plain)
    for term, plain in (
        (r"([Ii])(?:m|n dem) Finding", "n der zitierten Textstelle"),
        (r"([Ii])n den Findings", "n den zitierten Textstellen"),
        (r"([Ll])aut (?:dem )?Finding", "aut der zitierten Textstelle"),
        (r"([Dd])as Finding", "ie zitierte Textstelle"),
        (r"([Dd])es Findings", "er zitierten Textstelle"),
    )
)


def without_finding_terms(note: str) -> str:
    """Replace the internal word `Finding` where its German phrase is unambiguous."""
    for term, plain in _FINDING_TERMS:
        note = term.sub(rf"\g<1>{plain}", note)
    return note
