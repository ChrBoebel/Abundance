"""Recognize copies and versions of one scholarly work."""

from __future__ import annotations

import re
import unicodedata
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


def title_key(title: str, url: str = "") -> str | None:
    """Return a comparable form of a specific title, or None for a short one.

    With the link of the page, its own site name is cut as well.
    """
    text = _TITLE_TAG.sub("", unicodedata.normalize("NFKC", title)).strip()
    while (match := _TITLE_TAIL.search(text)) and _is_site_name(match["tail"], url):
        text = text[: match.start()]
    terms = re.findall(r"\w+", text.casefold())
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
