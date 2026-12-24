"""Recognize copies and versions of one scholarly work."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from urllib.parse import parse_qsl, unquote, urlsplit

from abundance_research.domain import (
    EvidenceRecord,
    NoticeSource,
    PublicationNotice,
    PublicationStatus,
)

_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>]+")
_DOI_SIGNS = str.maketrans({"%": "%25", "#": "%23", "?": "%3F"})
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
    """Return a bare lower-case DOI from a DOI, a DOI link or `doi:` notation.

    Only links are encoded and can carry a query. In a bare DOI, the signs `%`, `?`
    and `#` belong to the name, so normalizing twice changes nothing.
    """
    if not value:
        return None
    text = value.strip().casefold()
    if "/" not in text:
        # The value was encoded as a whole. Decode it once, never until it fits.
        text = unquote(text).casefold()
    if link := re.match(r"https?://(?:dx\.)?doi\.org/", text):
        # Cut before decoding. An encoded "?" or "#" is part of the name.
        text = unquote(re.split(r"[?#]", text[link.end() :], maxsplit=1)[0]).casefold()
    else:
        text = re.sub(r"^doi:\s*", "", text)
    return text if _DOI.fullmatch(text) else None


def doi_url(doi: str) -> str:
    """Return the link of a bare DOI. Signs that would end or decode the path are encoded."""
    return "https://doi.org/" + doi.translate(_DOI_SIGNS)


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
        # The path is decoded already. A second time would change names with "%".
        path = re.sub(r"^doi:\s*", "", path)
        return _doi_key(path) if _DOI.fullmatch(path) else None
    if host in _ARXIV_HOSTS:
        match = _ARXIV_WORK.fullmatch(path)
        return "arxiv:" + match["work"] if match else None
    return None


# Views of one article that publishers append to its DOI.
_VIEW = re.compile(
    r"(?:/(?:abstract|epdf|epub|full|fulltext|html|meta|pdf|references|summary|tables)"
    r"|\.(?:abstract|epdf|full|full-text|html?|long|pdf|short))$"
)
_PATH_DOI = re.compile(r"(?:^|/)(10\.\d{4,9}/[^\s?#]+)$")


def page_dois(url: str) -> list[str]:
    """Return the possible spellings of the DOI in the link of an article page.

    Only a DOI that ends the path names the page itself. One in a search query or
    in the text can belong to any other work.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return []
    path = unquote(parts.path).lower()
    if parts.hostname == "journals.plos.org":
        path = "/" + next((v for k, v in parse_qsl(parts.query.lower()) if k == "id"), "")
    match = _PATH_DOI.search(path.rstrip("/"))
    if match is None:
        return []
    names = [match[1]]
    while (shorter := _VIEW.sub("", names[-1])) != names[-1] and _DOI.fullmatch(shorter):
        names.append(shorter)
    if names[-1].startswith("10.1101/"):
        # Preprint servers number the versions of one DOI.
        names.append(re.sub(r"v\d+$", "", names[-1]))
    return list(dict.fromkeys(names))


# A mark set by the publisher. A headline such as "Why retracted papers live on" has none.
_MARK = re.compile(
    r"^\W*(?:retracted|withdrawn)(?:\s+(?:article|chapter|paper))?\s*[:\])]\s*"
    r"|\s*[(\[]\s*(?:retracted|withdrawn)\b[^)\]]{0,80}[)\]]\s*$",
    re.IGNORECASE,
)


def is_marked_retracted(title: str) -> bool:
    """Tell whether a title carries the publisher's mark of a retraction."""
    return bool(_MARK.search(title))


_WEIGHT = [
    PublicationStatus.CORRECTED,
    PublicationStatus.REINSTATED,
    PublicationStatus.UNCLEAR,
    PublicationStatus.EXPRESSION_OF_CONCERN,
    PublicationStatus.RETRACTED,
]


def weightiest(notices: Iterable[PublicationNotice]) -> PublicationNotice | None:
    """Combine the notices of all copies of one work.

    Pages often keep their old mark after a reinstatement. The dated entry of the
    list then counts, with a doubt.
    """
    found = list(notices)
    reinstated = [n for n in found if n.status is PublicationStatus.REINSTATED]
    if reinstated and all(
        n.source is NoticeSource.PAGE for n in found if n.status is PublicationStatus.RETRACTED
    ):
        marked = any(n.source is NoticeSource.PAGE for n in found)
        found = [n for n in found if n.source is NoticeSource.REGISTRY]
        if marked:
            return reinstated[0].model_copy(update={"uncertain": True})
    return max(found, key=lambda n: (n.excludes, _WEIGHT.index(n.status)), default=None)


def _doi_key(doi: str | None) -> str | None:
    if doi is None:
        return None
    # arXiv assigns a DOI to every preprint. Treat both names as one work.
    match = _ARXIV_WORK.fullmatch(doi)
    return "arxiv:" + match["work"] if match else "doi:" + doi


def _host_labels(url: str) -> list[str]:
    try:
        host = (urlsplit(url).hostname or "").casefold().removeprefix("www.")
    except ValueError:
        return []
    return host.split(".")[:-1]


def _is_site_name(tail: str, url: str) -> bool:
    """Accept a known site, or a name that the host of the page itself carries."""
    name = tail.strip().casefold()
    if name in _SITE_NAMES:
        return True
    labels = _host_labels(url)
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


# Only initials can stand in the middle, because `Evidence From Example` is no person.
_OWNER = re.compile(r"[A-ZÀ-Þ][\w'’-]*\.?\s+(?:[A-ZÀ-Þ]\.?\s+){0,2}[A-ZÀ-Þ][\w'’-]+")


def _is_site_owner(match: re.Match[str], url: str) -> bool:
    """Accept `Title | Ada B. Example` on the personal site example.university.edu.

    A dash can also set off a subtitle, so only the signs that sites use count.
    """
    name = match["tail"].strip()
    if match[0].strip()[0] not in "|·•:" or not _OWNER.fullmatch(name):
        return False
    words = _title_words(name)
    if not _ABOUT_A_TITLE.isdisjoint(words):
        return False
    return len(words[-1]) >= 4 and _host_labels(url)[:1] in ([words[-1]], [words[0] + words[-1]])


# `SITE - EJ123456 - Title., Journal, 1999`: name of the catalog, its number, the source.
_CATALOG_ENTRY = re.compile(
    r"\s*(?P<site>[^\W\d_]{2,20})\s+[|:–—-]\s+[A-Z]{1,4}\d{5,}\s+[|:–—-]\s+(?P<title>\S.*)"
)
_CATALOG_SOURCE = re.compile(
    r"(?:\.|(?<=[?!])),\s+[^.?!]{3,120},\s+(?:19|20)\d{2}(?:-[A-Z][a-z]{2})?\s*$"
)


def _catalog_title(title: str, url: str) -> str:
    """Cut the catalog data around a title, but only on the site that the entry names.

    The source needs the full stop that closes the title and a journal. Reports that
    reuse a title every year differ in the year alone and keep it.
    """
    match = _CATALOG_ENTRY.fullmatch(title)
    if match is None or match["site"].casefold() not in _host_labels(url):
        return title
    return _CATALOG_SOURCE.sub("", match["title"])


def bare_title(title: str, url: str = "") -> str:
    """Cut format tags, a retraction mark, authors and what a site adds to a title."""
    text = _TITLE_TAG.sub("", unicodedata.normalize("NFKC", title)).strip()
    # A marked and an unmarked copy are the same work.
    text = _MARK.sub("", text) or text
    text = _catalog_title(text, url)
    while (match := _TITLE_TAIL.search(text)) and (
        _is_site_name(match["tail"], url) or _is_site_owner(match, url)
    ):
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


_OPENING_CHARS = 700
_LINE_BREAK = re.compile(r"(?<=\w)[-\u00ad]\s*\n\s*(?=[^\W\d_])")
# `Comment on "Title"` and `Title: A Replication` print the title of another work.
_ABOUT_A_TITLE = frozenset(
    "comment comments reply response rejoinder correction corrigendum erratum retraction review"
    " critique reanalysis replication replicating revisited discussion summary kommentar"
    " erwiderung replikation berichtigung zusammenfassung".split()
)
# The name of a series or volume is printed on many different works.
_SERIES = frozenset("journal proceedings vol volume issue conference handbook series band".split())


def _prints_title(record: EvidenceRecord, title: str | None) -> bool:
    """Tell whether a text opens with this title as its own.

    A file is often listed under its file name or an author and year. If its text also
    prints the title it is listed under, that one is its own and the other only cited.
    """
    words = (title or "").split()
    if not words or not _SERIES.isdisjoint(words):
        return False
    opening = _LINE_BREAK.sub("", record.excerpt[:_OPENING_CHARS])
    text = f" {' '.join(_title_words(opening))} "
    before, found, after = text.partition(f" {title} ")
    if not found or not _ABOUT_A_TITLE.isdisjoint([*before.split()[-4:], *after.split()[:4]]):
        return False
    listed = " ".join(_title_words(bare_title(record.title, record.url)))
    if len(listed.split()) < 3 or f" {listed} " in f" {title} ":
        return True
    return f" {listed} " not in text and _ABOUT_A_TITLE.isdisjoint(listed.split())


def share_printed_title(first: EvidenceRecord, second: EvidenceRecord) -> bool:
    """Tell whether one text opens with the title that the other page is listed under.

    Hosts, titles of search results and extracted texts of copies can all differ. What
    stays is the title that a paper prints at its beginning.
    """
    return _prints_title(first, title_key(second.title, second.url)) or _prints_title(
        second, title_key(first.title, first.url)
    )


def with_printed_title(record: EvidenceRecord, other: EvidenceRecord) -> EvidenceRecord:
    """List a file under the title it prints, as given by a copy, and not its file name."""
    if title_key(record.title, record.url) or not _prints_title(
        record, title_key(other.title, other.url)
    ):
        return record
    return record.model_copy(update={"title": bare_title(other.title, other.url)})


def _is_copy(first: EvidenceRecord, second: EvidenceRecord) -> bool:
    ids = publication_id(first.url), publication_id(second.url)
    if ids[0] and ids[0] == ids[1]:
        return True
    names = title_key(first.title, first.url), title_key(second.title, second.url)
    if names[0] and names[0] == names[1]:
        return True
    return share_printed_title(first, second)


def works_of(records: Sequence[EvidenceRecord]) -> dict[str, str]:
    """Map every record to the first record that holds the same work."""
    work = {record.id: record.id for record in records}
    for index, record in enumerate(records):
        for other in records[:index]:
            if work[record.id] != work[other.id] and _is_copy(record, other):
                # Two files without a title can be linked by the page that names both.
                joined, kept = work[record.id], work[other.id]
                work = {ref: kept if name == joined else name for ref, name in work.items()}
    return work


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
