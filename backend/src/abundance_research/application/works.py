"""Recognize copies and versions of one scholarly work."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from urllib.parse import unquote, urlsplit

_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>]+")
_ARXIV_WORK = re.compile(
    r"(?:(?:abs|pdf|html)/|10\.48550/arxiv\.)"
    r"(?P<work>\d{4}\.\d{4,5}|[a-z][a-z.-]*/\d{7})(?:v\d+)?(?:\.pdf)?/?",
    re.ASCII,
)
_NATURE_ARTICLE = re.compile(
    r"/articles/(?P<work>s\d{5}-\d{3}-\d{5}-[0-9x])(?:\.pdf)?/?", re.ASCII
)
_NBER_PAPER = re.compile(r"/papers/(?P<work>w\d{4,5})/?", re.ASCII)
_NBER_PDF = re.compile(
    r"/system/files/working_papers/(?P<work>w\d{4,5})/"
    r"(?:(?P=work)|revisions/(?P=work)\.rev\d+)\.pdf",
    re.ASCII,
)
_ARXIV_HOSTS = {"arxiv.org", "export.arxiv.org", "ar5iv.labs.arxiv.org"}
_DOI_HOSTS = {"doi.org", "dx.doi.org"}
# Site names that search results append to a title. Cut only these, because a
# trailing "- Part 2" distinguishes two works.
_SITE_NAMES = {
    "arxiv", "ideas/repec", "jstor", "nature", "nber", "openreview", "osf", "pmc",
    "pubmed", "pubmed central", "repec", "researchgate", "sciencedirect", "semantic scholar",
    "springerlink", "ssrn", "wiley online library",
}  # fmt: skip
_SEPARATOR = r"\s(?:[|–—·•-]|::)\s"
_TITLE_TAIL = re.compile(rf"\s*{_SEPARATOR}\s*(?P<tail>(?:(?!{_SEPARATOR}).){{1,60}})$")
_TITLE_TAG = re.compile(r"^\s*\[(?:pdf|\d{4}\.\d{4,5}(?:v\d+)?)\]", re.IGNORECASE)


def normalize_doi(value: str | None) -> str | None:
    """Return a bare lower-case DOI from a DOI, a DOI link or `doi:` notation."""
    if not value:
        return None
    text = unquote(value.strip()).casefold()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    return text if _DOI.fullmatch(text) else None


def publication_id(url: str) -> str | None:
    """Read `doi:` or `arxiv:` identity from links that state it explicitly."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold().rstrip(".").removeprefix("www.")
    except ValueError:
        return None
    path = unquote(parts.path)
    if host == "nature.com":
        match = _NATURE_ARTICLE.fullmatch(path)
        return "doi:10.1038/" + match["work"] if match else None
    if host == "nber.org":
        match = _NBER_PAPER.fullmatch(path) or _NBER_PDF.fullmatch(path)
        return "doi:10.3386/" + match["work"] if match else None
    path = path.lstrip("/").casefold()
    if host in _DOI_HOSTS:
        return _doi_key(normalize_doi(path))
    if host in _ARXIV_HOSTS:
        match = _ARXIV_WORK.fullmatch(path)
        return "arxiv:" + match["work"] if match else None
    return None


def _doi_key(doi: str | None) -> str | None:
    if doi is None:
        return None
    # arXiv assigns a DOI to every preprint. Treat both names as one work.
    match = _ARXIV_WORK.fullmatch(doi)
    return "arxiv:" + match["work"] if match else "doi:" + doi


def _is_site_name(tail: str, url: str) -> bool:
    """Accept a known site, or a name that the host of the page itself carries."""
    name = tail.strip().casefold()
    if name in _SITE_NAMES:
        return True
    try:
        labels = (urlsplit(url).hostname or "").casefold().split(".")[:-1]
    except ValueError:
        return False
    compact = re.sub(r"\W+", "", name).removeprefix("the")
    return len(compact) >= 4 and any(
        label.replace("-", "").removeprefix("the") == compact for label in labels
    )


_NAME = r"[A-ZÀ-Þ][\w.'’-]*(?:\s+(?:(?:van|von|de|der|den|di|da|la|le|del|bin|al)\s+)*[A-ZÀ-Þ][\w.'’-]*){1,4}"
# At least two full names, because a title itself may end in `by Jane Austen`.
_BYLINE = re.compile(
    rf"\s+(?:by|von)\s+{_NAME}(?:\s*(?:,|;|&|\band\b|\bund\b)\s*(?:and\s+|und\s+)?{_NAME})+"
    r"(?:\s*,?\s*et al\.?)?\s*$"
)


def bare_title(title: str, url: str = "") -> str:
    """Cut format tags, a list of authors and the site that shows the page."""
    text = _TITLE_TAG.sub("", unicodedata.normalize("NFKC", title)).strip()
    while (match := _TITLE_TAIL.search(text)) and _is_site_name(match["tail"], url):
        text = text[: match.start()]
    return _BYLINE.sub("", text)


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.casefold())
    return {tuple(words[index : index + 6]) for index in range(len(words) - 5)}


def is_same_text(first: str, second: str) -> bool:
    """Tell whether most of the shorter text occurs word for word in the other one.

    It recognizes an abstract on two sites and a reprinted press release, even
    under different titles. A few shared quotations are not enough.
    """
    small, large = sorted((_shingles(first), _shingles(second)), key=len)
    return len(small) >= 40 and len(small & large) >= 0.6 * len(small)


_QUOTED = re.compile(r"(?<!\w)[„“”\"«»‚‘'](?P<title>[^„“”\"«»\n]{20,300}?)[“”\"«»’‘'](?!\w)")


def _title_words(title: str) -> list[str]:
    return re.findall(r"\w+", title.casefold())


def _is_near(words: Sequence[str], other: Sequence[str]) -> bool:
    """Accept one wrong word in eight. A different number names a different work."""
    if len(words) < 6 or len(words) != len(other):
        return False
    wrong = [pair for pair in zip(words, other, strict=True) if pair[0] != pair[1]]
    return len(wrong) <= max(1, len(words) // 8) and not any(
        char.isdigit() for pair in wrong for word in pair for char in word
    )


def near_titles(text: str, titles: Sequence[str]) -> list[tuple[str, str]]:
    """Pair every title quoted in a text with the known title that it means."""
    known = [bare_title(title).rstrip(". ") for title in titles]
    pairs = []
    for match in _QUOTED.finditer(text):
        words = _title_words(match["title"])
        close = [title for title in known if _is_near(words, _title_words(title))]
        exact = [title for title in close if _title_words(title) == words]
        if chosen := next(iter([*exact, *close]), None):
            pairs.append((match["title"], chosen))
    return pairs


def exact_titles(text: str, titles: Sequence[str]) -> str:
    """Correct a quoted title that differs in a word from a study that was read."""
    for quoted, title in near_titles(text, titles):
        if _title_words(quoted) != _title_words(title):
            text = text.replace(quoted, title)
    return text


def title_key(title: str, url: str = "") -> str | None:
    """Return a comparable form of a specific title, or None for a short one.

    With the link of the page, its own site name is cut as well.
    """
    terms = re.findall(r"\w+", bare_title(title, url).casefold())
    return " ".join(terms) if len(terms) >= 6 else None


def work_key(*, doi: str | None = None, url: str = "", title: str = "", year: int | None = None) -> str:
    """Name one work: `doi:` or `arxiv:` first, then a specific title, then the link.

    `year` separates periodical works that reuse a title, and only applies there.
    """
    explicit = _doi_key(normalize_doi(doi)) or publication_id(url)
    if explicit:
        return explicit
    name = title_key(title, url)
    if name:
        return f"title:{name}" + (f":{year}" if year else "")
    return f"url:{url}"


class WorkIndex:
    """Assign one stable key to records that share an identifier or a specific title.

    A lead can carry a DOI while the opened page only repeats the title.
    """

    def __init__(self) -> None:
        """Start without known works."""
        self._keys: dict[str, str] = {}

    def resolve(self, key: str, *, url: str = "", title: str = "") -> str:
        """Return the key of a known copy, or register this work under `key`."""
        name = title_key(title, url)
        aliases = [key, publication_id(url), f"title:{name}" if name else None]
        if url:
            aliases.append(f"url:{url}")
        known = [alias for alias in aliases if alias]
        chosen = next((self._keys[alias] for alias in known if alias in self._keys), key)
        for alias in known:
            self._keys.setdefault(alias, chosen)
        return chosen

    def join(self, key: str, target: str) -> None:
        """Treat two known keys as one work from now on."""
        self._keys = {
            alias: target if chosen == key else chosen for alias, chosen in self._keys.items()
        }
