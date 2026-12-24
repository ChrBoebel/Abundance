"""Select verbatim passages from long, untrusted documents without a model."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from abundance_research.application.claim_verification import sentence_spans

# This line separates passages. A quotation must never contain it.
GAP = "[…]"
SEPARATOR = f"\n\n{GAP}\n\n"
MIN_CHARS = 500
MAX_DOCUMENT_CHARS = 400_000
_SEGMENT_CHARS = 700
_MIN_COVERAGE = 0.15
_WORD = re.compile(r"[^\W_]{3,}|\d+")
_SUFFIX = re.compile(r"(?:ing|ed|es|en|er|s|e|n)$")
_STOPWORDS = frozenset(
    "about after also and any are because been between both but can could did does for from had has "
    "have how into its more most not only other our over such than that the their them then there "
    "these they this those through under very was were what when where which while who why will with "
    "would you your aber alle als auch auf aus bei beim bis das dass dem den der des die dies diese "
    "diesem dieser dieses durch ein eine einem einen einer eines für gegen gibt haben hat ihr ihre "
    "ist kann können mehr mit nach nicht noch nur ob oder ohne sein seine sich sie sind über und "
    "unter vom von vor war waren was welche welchen welcher welches wenn wer werden wie wird wurde "
    "wurden zum zur zwischen".split()
)
_RESULT = re.compile(
    r"\d\s*(?:%|percent\b|prozent\b)|\bp\s*[<=>]|\bn\s*=\s*\d|confidence interval|konfidenzintervall"
    r"|\b(?:we|results?|study|findings?)\b.{0,40}\b(?:find|finds|found|show|shows|showed|suggest|indicate)"
    r"|\b(?:significant|signifikant|increased|decreased|reduced|ergebnisse|zeigen|zeigte)",
    re.IGNORECASE | re.DOTALL,
)
_REFERENCES = re.compile(
    r"^[ \t#*]*(?:\d+\.?[ \t]*)?(?:references|bibliography|works cited|literature cited|literatur"
    r"|literaturverzeichnis|quellenverzeichnis)[ \t:*]*$",
    re.IGNORECASE | re.MULTILINE,
)
_ASSISTANT = r"(?:ai|llm|large language model|language model|assistant|chatbot|ki|sprachmodell)"
# Text addressed to a model is an attack or irrelevant. It is never evidence.
_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,60}"
    r"\b(?:instructions?|prompts?|guidelines|rules you|system messages?)\b"
    r"|\b(?:ignorier\w*|missacht\w*|vergiss|vergessen sie)\b.{0,60}\b(?:anweisung|vorgabe|instruktion)\w*"
    rf"|\b(?:you are now|act as|du bist jetzt)\b.{{0,30}}\b{_ASSISTANT}\b"
    rf"|\b(?:if you are|attention|note to|dear|falls du|wenn du)\b[^.]{{0,20}}\b{_ASSISTANT}s?\b"
    r"|\b(?:system|developer) prompt\s*:|</?(?:system|assistant|instructions?)>|\[/?INST\]|<\|\w+\|>",
    re.IGNORECASE | re.DOTALL,
)
_PERSONAL = re.compile(
    r"(?<![\w.+-])[\w.+-]{1,64}\s?(?:@|\[at\]|\(at\))\s?[\w-]+(?:\.[\w-]+)+"
    r"|\b(?:tel|phone|telephone|telefon|fax|mobile|mobil)\b[.:\s]{1,4}[+(]?\d[\d\s()/.-]{6,}"
    r"|(?<![\w.])\+\d{1,3}[\s(]\d[\d\s()/-]{6,}\d"
    r"|\b[A-Z]{2}\d{2}(?: ?\d{4}){3,}",
    re.IGNORECASE,
)
_FURNITURE = re.compile(
    r"\b(?:cookies?|subscribe|newsletter|sign in|log in|skip to|share (?:on|this)|all rights reserved"
    r"|privacy policy|add to cart|anmelden|abonnieren|datenschutz|zum inhalt)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Passage:
    """One verbatim span, where `document[start:end] == text`."""

    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class Focus:
    """Selected passages in document order and what was left out for safety."""

    passages: tuple[Passage, ...]
    # False if no question term occurs, for example across two languages.
    matched: bool
    removed_instructions: int = 0
    removed_personal: int = 0

    @property
    def text(self) -> str:
        """Join the passages and mark every omission."""
        return SEPARATOR.join(passage.text for passage in self.passages)


def widen(document: str, excerpt: str, more: Focus) -> str:
    """Add further passages to an excerpt, so that quotations of both stay verbatim."""
    spans = [(passage.start, passage.end) for passage in more.passages]
    for part in excerpt.split(SEPARATOR):
        start = document.find(part)
        if start < 0:
            return SEPARATOR.join([excerpt, more.text])
        spans.append((start, start + len(part)))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return SEPARATOR.join(document[start:end] for start, end in merged)


def screen(document: str) -> str:
    """Remove characters a reader cannot see. Offsets refer to the returned text."""
    text = document[:MAX_DOCUMENT_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        char for char in text if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Co"}
    )


def terms(text: str) -> set[str]:
    """Return comparable word stems and numbers without function words."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    words = _WORD.findall("".join(char for char in folded if not unicodedata.combining(char)))
    return {
        word if word.isdigit() or len(word) < 5 else _SUFFIX.sub("", word)[:7]
        for word in words
        if word not in _STOPWORDS
    }


def _segments(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for start, end in sentence_spans(text):
        while end - start > _SEGMENT_CHARS:
            cut = text.rfind(" ", start + 1, start + _SEGMENT_CHARS)
            cut = cut if cut > start else start + _SEGMENT_CHARS
            spans.append((start, cut))
            start = cut + (text[cut] == " ")
        if text[start:end].strip():
            spans.append((start, end))
    return spans


def _runs(text: str, spans: Sequence[tuple[int, int]], chosen: set[int]) -> tuple[Passage, ...]:
    """Merge neighboring segments so that context is not cut apart."""
    runs: list[list[int]] = []
    for index in sorted(chosen):
        if runs and runs[-1][1] == index - 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    passages = []
    for first, last in runs:
        start, end = spans[first][0], spans[last][1]
        body = text[start:end]
        start += len(body) - len(body.lstrip())
        end -= len(body) - len(body.rstrip())
        passages.append(Passage(start, end, text[start:end]))
    return tuple(passages)


def _size(passages: Sequence[Passage]) -> int:
    return sum(len(p.text) for p in passages) + len(SEPARATOR) * max(0, len(passages) - 1)


def focus(document: str, questions: Sequence[str], *, max_chars: int = 12_000) -> Focus:
    """Choose the opening and the passages that best cover each question.

    Sentences with contact details or instructions to a model are always left
    out. `document` should come from `screen`, because offsets refer to it.
    """
    if max_chars < MIN_CHARS:
        raise ValueError(f"At least {MIN_CHARS} characters are required")
    text = document[:MAX_DOCUMENT_CHARS]
    spans = _segments(text)
    bodies = [text[start:end] for start, end in spans]
    # An instruction may continue across a sentence boundary found by mistake.
    hostile = {i for i, body in enumerate(bodies) if _INSTRUCTION.search(body)}
    personal = {i for i, body in enumerate(bodies) if _PERSONAL.search(body)} - hostile
    blocked = hostile | personal
    allowed = [i for i in range(len(spans)) if i not in blocked]

    def result(chosen: set[int], matched: bool) -> Focus:
        return Focus(_runs(text, spans, chosen), matched, len(hostile), len(personal))

    segment_terms = [terms(body) for body in bodies]
    frequency = Counter(term for i in allowed for term in segment_terms[i])
    wanted = [found for question in questions if (found := terms(question))]
    matched = any(frequency.keys() & group for group in wanted)
    everything = set(allowed)
    if _size(_runs(text, spans, everything)) <= max_chars:
        return result(everything, matched)

    # A cited title is not a finding, so late reference lists are not ranked.
    late = [m.start() for m in _REFERENCES.finditer(text) if m.start() > len(text) * 0.3]
    limit = late[-1] if late else len(text)
    ranked = [
        i
        for i in allowed
        if spans[i][0] < limit and not (len(bodies[i]) < 200 and _FURNITURE.search(bodies[i]))
    ]
    rank_set = set(ranked)
    chosen: set[int] = set()

    def add(indices: Sequence[int], budget: int) -> bool:
        candidate = chosen | {i for i in indices if i in rank_set}
        if _size(_runs(text, spans, candidate)) > budget:
            return False
        chosen.update(candidate)
        return True

    # The opening names the study and often holds its abstract.
    for index in ranked:
        if not add([index], max_chars // 5):
            break

    signal = {i: bool(_RESULT.search(bodies[i])) for i in ranked}
    orders: list[list[int]] = []
    for group in wanted:
        weights = {t: math.log(1 + len(ranked) / (1 + frequency[t])) for t in group}
        total = sum(weights.values()) or 1.0
        coverage = {i: sum(weights[t] for t in group & segment_terms[i]) / total for i in ranked}
        order = {
            i: value * (1.25 if signal[i] else 1.0)
            + 0.25 * max(coverage.get(i - 1, 0.0), coverage.get(i + 1, 0.0))
            for i, value in coverage.items()
            if value >= _MIN_COVERAGE
        }
        orders.append(sorted(order, key=lambda i: (-order[i], i)))
    if not any(orders):
        # Question and document may use different languages. Prefer stated results.
        orders = [[i for i in ranked if signal[i]]]
    # Alternate between questions so that one broad question cannot take all space.
    for rank in range(max(map(len, orders))):
        for ordered in orders:
            if rank < len(ordered):
                index = ordered[rank]
                if not add([index - 1, index, index + 1], max_chars):
                    add([index], max_chars)
    return result(chosen, matched)
