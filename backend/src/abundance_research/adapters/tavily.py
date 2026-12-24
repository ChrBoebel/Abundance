"""Read-only Tavily evidence adapter."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from datetime import datetime
from hashlib import sha256
from typing import Any, Protocol
from urllib.parse import parse_qsl, unquote, urlsplit

from tavily import AsyncTavilyClient  # type: ignore[import-untyped]
from tavily.errors import (  # type: ignore[import-untyped]
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    UsageLimitExceededError,
)

from abundance_research.application.claim_verification import sentence_spans
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.focus import GAP, Focus, focus, screen
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.application.works import (
    doi_url,
    is_marked_retracted,
    normalize_doi,
    page_dois,
    publication_id,
    work_key,
)
from abundance_research.domain import (
    Confidence,
    EvidenceRecord,
    EvidenceRelation,
    Lead,
    NoticeSource,
    Origin,
    PublicationNotice,
    PublicationStatus,
    ResearchUnit,
    SourceAssessment,
    SourceKind,
    TrackResult,
)
from abundance_research.observability import WebUsage

_ACADEMIC_HOSTS = (
    "arxiv.org",
    "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "openreview.net",
    "aclanthology.org",
    "proceedings.mlr.press",
    "dl.acm.org",
    "ieeexplore.ieee.org",
    "nature.com",
    "science.org",
    "journals.plos.org",
    "link.springer.com",
    "sciencedirect.com",
    "ssrn.com",
    "nber.org",
    "osf.io",
    "zenodo.org",
)
_OFFICIAL_HOSTS = ("gov.uk", "gov.au", "bund.de", "destatis.de")
_DNS_LABEL = re.compile(rb"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE)
_OFFICIAL_RECORD = re.compile(
    r"/(data|datasets|statistics|daten|statistik|reports|berichte)"
    r"(?:/[a-z0-9_-][a-z0-9._~-]*)+/?",
    re.IGNORECASE | re.ASCII,
)


def _under_domain(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _valid_host(url: str) -> bool:
    parts = urlsplit(url)
    if not parts.hostname or parts.port == 0:
        return False
    if ":" in parts.hostname:  # urlsplit already validated the IPv6 literal.
        return True
    try:
        name = parts.hostname.encode("idna").removesuffix(b".")
    except UnicodeError:
        return False
    return len(name) <= 253 and all(_DNS_LABEL.fullmatch(label) for label in name.split(b"."))


class TavilyClient(Protocol):
    """Narrow client surface used by the evidence adapter."""

    async def search(self, query: str, **kwargs: Any) -> Mapping[str, Any]:
        """Return one Tavily search response."""


class TavilyEvidenceSource:
    """Normalize Tavily results into bounded Abundance evidence records."""

    name = "tavily"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: TavilyClient | None = None,
        timeout_seconds: float = 45.0,
        max_excerpt_chars: int = 12000,
    ) -> None:
        """Initialize a read-only client or accept a test double."""
        if client is None and not api_key:
            raise ResearchFailure(
                FailureCode.CONFIGURATION,
                "Die Evidenzsuche ist nicht konfiguriert.",
            )
        self._client: TavilyClient = client or AsyncTavilyClient(api_key=api_key)
        self._timeout_seconds = timeout_seconds
        self._max_excerpt_chars = max_excerpt_chars

    async def search(
        self,
        unit: ResearchUnit,
        *,
        max_results: int,
    ) -> Sequence[EvidenceRecord]:
        """Search once for a policy-approved question and normalize the response."""
        # A soft preference leaves room for official statistics and author sites.
        # Keep the independent search for counterevidence free of this bias.
        preference = {}
        if unit.relation is EvidenceRelation.CONTEXT:
            preference = {"include_domains": list(_ACADEMIC_HOSTS), "include_domains_mode": "prefer"}
        try:
            response = await self._client.search(
                unit.question,
                search_depth="advanced",
                max_results=max_results,
                include_answer=False,
                include_raw_content="text",
                include_images=False,
                timeout=self._timeout_seconds,
                **preference,
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            code = FailureCode.RATE_LIMITED if status == 429 else FailureCode.PROVIDER_UNAVAILABLE
            raise ResearchFailure(
                code,
                "Die Evidenzsuche ist vorübergehend nicht verfügbar.",
                retryable=status == 429 or status is None or (isinstance(status, int) and status >= 500),
                cause=exc,
            ) from exc

        results = response.get("results", [])
        if not isinstance(results, list):
            return []
        records: list[EvidenceRecord] = []
        for item in results[:max_results]:
            if not isinstance(item, Mapping):
                continue
            record = self._normalize_result(item, unit)
            if record is not None:
                records.append(record)
        return records

    def _normalize_result(
        self,
        item: Mapping[str, Any],
        unit: ResearchUnit,
    ) -> EvidenceRecord | None:
        raw_url = item.get("url")
        if not isinstance(raw_url, str) or not raw_url.isprintable() or len(raw_url) > 4000:
            return None
        # Never truncate a URL into a different citation. Use the same
        # normalized URL for classification, identity and publication.
        url = ResearchCapabilityPolicy.normalize_source_url(raw_url)
        if not url or len(url) > 4000 or not _valid_host(url):
            return None
        title = item.get("title")
        excerpt = item.get("raw_content")
        if not isinstance(excerpt, str) or not excerpt.strip():
            excerpt = item.get("content")
        if not isinstance(title, str) or not title.strip():
            return None
        if not isinstance(excerpt, str) or not excerpt.strip():
            return None

        assessment = self._assess_source(url)
        published_at = self._parse_timestamp(item.get("published_date"))
        evidence_id = f"ev-{sha256(url.encode('utf-8')).hexdigest()[:20]}"
        return EvidenceRecord(
            id=evidence_id,
            title=title.strip()[:500],
            url=url,
            excerpt=excerpt.strip()[: self._max_excerpt_chars],
            published_at=published_at,
            assessment=assessment,
            relation=unit.relation,
            research_unit_id=unit.id,
            metadata={
                "provider": self.name,
                "query": unit.question,
                "score": item.get("score"),
            },
        )

    @staticmethod
    def _assess_source(url: str) -> SourceAssessment:
        """Estimate provenance from a normalized URL without inferring claim support."""
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        # PubMed is an index on a government host. An academic affiliation
        # or repository alone cannot distinguish research from commentary.
        if host.endswith((".edu", ".ac.uk")) or _under_domain(host, _ACADEMIC_HOSTS):
            return SourceAssessment(
                source_kind=SourceKind.ACADEMIC,
                limitations=["Academic hosting does not establish original research or peer review."],
            )
        official = host.endswith(".gov") or _under_domain(host, _OFFICIAL_HOSTS)
        record = _OFFICIAL_RECORD.fullmatch(parts.path)
        if official and parts.scheme == "https" and parts.port is None and record:
            # A report may summarize other work. Reserve the stronger signal
            # for likely datasets and statistics, never for a host alone.
            report = record.group(1).lower() in {"reports", "berichte"}
            return SourceAssessment(
                source_kind=SourceKind.PRIMARY,
                credibility=Confidence.MEDIUM if report else Confidence.HIGH,
                is_primary=True,
                limitations=["Official record inferred from host and path. Verify original provenance."],
            )
        return SourceAssessment(
            limitations=["Primary-source status was not established automatically."],
        )

    @staticmethod
    def _parse_timestamp(value: Any) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None


# Profiles expose people rather than findings. The other sites distribute
# copies without permission. Neither is a citable source.
_EXCLUDED_HOSTS = (
    "facebook.com", "instagram.com", "linkedin.com", "tiktok.com", "x.com", "twitter.com",
    "pinterest.com", "threads.net", "pastebin.com", "whitepages.com", "spokeo.com",
    "annas-archive.org", "libgen.is", "libgen.rs", "sci-hub.se", "sci-hub.st", "sci-hub.ru",
    "z-lib.org",
)  # fmt: skip
# A metadata record is not the original it describes.
_METADATA_HOSTS = ("openalex.org", "api.crossref.org", "api.openalex.org")
_PRIVATE_SUFFIXES = (
    "corp", "home", "internal", "intranet", "invalid", "lan", "local", "localhost", "onion", "private",
)  # fmt: skip
# Such parameters turn a link into a personal or temporary permission.
_SECRET_PARAMETERS = {
    "access_token", "apikey", "api_key", "auth", "authkey", "jsessionid", "password", "phpsessid",
    "resourcekey", "sessionid", "sharetoken", "sig", "signature", "token", "x-amz-signature",
    "x-goog-signature",
}  # fmt: skip
_BLOCKED = re.compile(
    r"verify (?:that )?you are (?:a )?human|are you a robot|enable (?:javascript|cookies)|unusual traffic"
    r"|access (?:to this page has been )?denied|403 forbidden|404 not found|page not found"
    r"|just a moment|checking your browser|(?:complete|solve) the captcha|request blocked|zugriff verweigert"
    r"|seite nicht gefunden|javascript aktivieren|(?:sign|log) in to (?:continue|read|view)"
    r"|subscribe to (?:continue|read)|anmelden, um",
    re.IGNORECASE,
)
_CONFIDENTIAL = re.compile(
    r"^\W*(?:strictly |streng )?(?:confidential|vertraulich)\b[^\n]{0,80}$"
    r"|\b(?:for )?internal use only\b|\bnot for (?:public )?(?:distribution|release)\b"
    r"|\bnur für den (?:internen|dienstlichen) gebrauch\b",
    re.IGNORECASE | re.MULTILINE,
)
_GENERIC_TITLE = re.compile(
    r"(?:untitled|home|homepage|index|pdf|document|download|full text|abstract|article|login"
    r"|microsoft word\b.*|.*\.(?:pdf|docx?|html?)|https?://.*)",
    re.IGNORECASE,
)
_NOTICE = re.compile(
    r"(?:correction|corrigendum|erratum|addendum)(?: to)?\b"
    r"|(?:reply|response) to\b|(?:comments?|commentary) on\b|(?:review|summary) of\b"
)
# The mark of a publisher directly before the title of the work, in `_words` form.
_MARK_BEFORE = re.compile(
    r"\b(?:(?:retracted|withdrawn)(?: (?:article|chapter|paper))?"
    r"|retraction(?: (?:note|notice))?(?: (?:to|of))?)$"
)
_LABELLED_DOI = re.compile(r"(?:\bdoi\s*:?\s*|\bdoi\.org/)(10\.\d{4,9}/[^\s\"<>]+)", re.IGNORECASE)
# On such a line, a DOI names the work that the page answers or changes.
_ABOUT_ANOTHER = re.compile(
    r"\b(?:comment(?:s|ary)?|repl(?:y|ies)|response|erratum|corrections?|corrigendum|refers?|cited?"
    r"|cites|retractions?|retracted|related|updates?|references?)\b[^\n]*$",
    re.IGNORECASE,
)
_IDENTITY_CHARS = 3000
_MAX_QUERY_CHARS = 400
_MAX_URLS = 20
_EXTRACT_ROUNDS = 2
_FALLBACK_RESULTS = 5
_FULL_TEXT_CHARS = 4000
# These pages show an abstract, however long their lists of related work are.
_ABSTRACT_PAGE = re.compile(
    r"https?://(?:pubmed\.ncbi\.nlm\.nih\.gov/\d+|(?:papers\.)?ssrn\.com/(?:abstract|sol3/papers)"
    r"|(?:export\.)?arxiv\.org/abs/|(?:www\.)?nber\.org/papers/w\d+/?$)",
    re.IGNORECASE,
)
_NATURE_DOI = re.compile(r"10\.1038/(s\d{5}-\d{3}-\d{5}-[0-9x])")
_OPENING_CHARS = 6000
_MAX_ACCOUNTS = 1024
# Runs collect their texts after every call. The limit only covers aborted ones.
_MAX_TEXT_UNITS = 64


class TavilyWebClient(TavilyClient, Protocol):
    """Client surface used to search the web and open known public links."""

    async def extract(self, urls: list[str], **kwargs: Any) -> Mapping[str, Any]:
        """Return one Tavily extraction response."""


def _failure(exc: Exception) -> ResearchFailure:
    """Hide provider details and tell a temporary problem from a permanent one."""
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None
    )
    limited = status == 429 or isinstance(exc, UsageLimitExceededError)
    refused = isinstance(exc, (BadRequestError, ForbiddenError, InvalidAPIKeyError)) or (
        isinstance(status, int) and 400 <= status < 500
    )
    return ResearchFailure(
        FailureCode.RATE_LIMITED if limited else FailureCode.PROVIDER_UNAVAILABLE,
        "Die Websuche ist vorübergehend nicht verfügbar.",
        retryable=limited or not refused,
        cause=exc,
    )


def _public_url(value: Any) -> str | None:
    """Accept only links that anyone can open without a personal permission."""
    if not isinstance(value, str) or not value.isprintable() or len(value) > 4000:
        return None
    url = ResearchCapabilityPolicy.normalize_source_url(value)
    if not url or len(url) > 4000 or not _valid_host(url):
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    try:
        if not ipaddress.ip_address(host).is_global:
            return None
    except ValueError:
        # Short, reserved and numeric names can point into a private network.
        suffix = host.rpartition(".")[2]
        if "." not in host or suffix in _PRIVATE_SUFFIXES or not suffix.replace("-", "").isalnum():
            return None
        if suffix.isdigit() or suffix.startswith("0x"):
            return None
    names = {name.casefold() for name, _ in parse_qsl(parts.query, keep_blank_values=True)}
    if names & _SECRET_PARAMETERS or ";jsessionid=" in parts.path.casefold():
        return None
    return None if _under_domain(host, _EXCLUDED_HOSTS) else url


def _words(text: str) -> str:
    """Compare wording without case, accents, punctuation or line-break hyphens."""
    joined = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    folded = unicodedata.normalize("NFKD", joined.casefold())
    return " ".join(re.findall(r"\w+", "".join(c for c in folded if not unicodedata.combining(c))))


def _readable(text: str) -> bool:
    """Reject refusals, login pages and documents marked as confidential."""
    if _CONFIDENTIAL.search(text[:2000]):
        return False
    return not (_BLOCKED.search(text[:1500]) and len(text.split()) < 150)


def _prose(selection: Focus, title: str) -> int:
    """Count full sentences. A title, a menu or a metadata table has none."""
    name = _words(title)
    count = 0
    for passage in selection.passages:
        for start, end in sentence_spans(passage.text):
            sentence = passage.text[start:end].strip()
            words = _words(sentence)
            count += (
                len(words.split()) >= 8
                and sentence.rstrip("\"'”’»)]")[-1:] in {".", "!", "?", "。"}
                and words != name
            )
    return count


def _same_work(lead: Lead, url: str, title: str, text: str) -> bool:
    """Require the title of the work in its text and no sign of another work."""
    wanted = _words(lead.title)
    known = {lead.key, *([f"doi:{lead.doi.casefold()}"] if lead.doi else [])}
    stated = publication_id(url)
    if stated and stated not in known:
        scheme = stated.partition(":")[0] + ":"
        if any(key.startswith(scheme) for key in known):
            return False
    # The result title may add a site name, but must not announce a reply.
    if not _NOTICE.match(wanted) and _NOTICE.match(_words(title)):
        return False
    opening = text[:_OPENING_CHARS]
    words = f" {_words(opening)} "
    doi = normalize_doi(lead.doi)
    identified = stated in known or bool(doi and doi in unquote(opening).casefold())
    before, found, _ = words.partition(f" {wanted} ")
    if not found:
        # Titles differ in markup or subtitles. Only an exact identifier allows that.
        parts = wanted.split()
        return identified and sum(f" {p} " in words for p in parts) >= 0.8 * len(parts)
    # "Reply to: ..." and "Correction to: ..." repeat the title of another work.
    tail = " ".join(before.split()[-3:])
    notice = [match for match in _NOTICE.finditer(tail) if match.end() == len(tail)]
    if notice and not _NOTICE.match(wanted):
        return False
    if len(wanted.split()) >= 6:
        return True
    # A short title needs a second agreement.
    surnames = [_words(name).split()[-1] for name in lead.authors if _words(name)]
    return identified or any(f" {name} " in words for name in surnames)


def _page_doi(url: str, text: str) -> str | None:
    """Return the DOI of the page itself, or None if its text names several.

    Cited works also have a DOI. Only the head of a scholarly page counts, and only
    if it names a single one without relating it to another work.
    """
    if (known := publication_id(url)) and known.startswith("doi:"):
        return known.removeprefix("doi:")
    if named := page_dois(url):
        return named[-1]
    if not _under_domain(urlsplit(url).hostname or "", _ACADEMIC_HOSTS):
        return None
    head = text[:_IDENTITY_CHARS]
    matches = list(_LABELLED_DOI.finditer(head))
    if any(_ABOUT_ANOTHER.search(head[: match.start()]) for match in matches):
        return None
    names = {match[1].rstrip(".,;:)]").lower() for match in matches}
    return names.pop() if len(names) == 1 else None


def _marked(url: str, title: str, *, linked: bool = False) -> PublicationNotice | None:
    """Accept a mark in the title of a scholarly page, not in a headline about it."""
    host = urlsplit(url).hostname or ""
    trusted = linked or _under_domain(host, _ACADEMIC_HOSTS) or bool(page_dois(url))
    if not trusted or not is_marked_retracted(title):
        return None
    return PublicationNotice(status=PublicationStatus.RETRACTED, source=NoticeSource.PAGE)


def _site_title(value: Any, text: str) -> str | None:
    """Use the reported title only if the page supports it, else its first heading."""
    # Some sites leave Markdown emphasis in their titles.
    title = " ".join(value.replace("**", " ").split())[:500] if isinstance(value, str) else ""
    if title and not _GENERIC_TITLE.fullmatch(title) and not _BLOCKED.search(title):
        content = f" {_words(text)} "
        parts = [part for part in _words(title).split() if len(part) > 3]
        if not parts or any(f" {part} " in content for part in parts):
            return title
    for line in text[:_OPENING_CHARS].splitlines():
        heading = " ".join(line.strip(" #*\t").split())
        if 4 <= len(heading.split()) <= 40 and len(heading) <= 300 and not _BLOCKED.search(heading):
            return heading
    return None


def _clip_query(text: str) -> str:
    """Respect the provider limit without cutting a word."""
    query = " ".join(text.split())
    if len(query) <= _MAX_QUERY_CHARS:
        return query
    return query[: _MAX_QUERY_CHARS + 1].rpartition(" ")[0] or query[:_MAX_QUERY_CHARS]


def _candidate_urls(lead: Lead) -> list[str]:
    """List public full-text links in order of preference, the DOI last."""
    urls: list[str] = []
    for value in (*lead.urls, *([doi_url(lead.doi)] if lead.doi else [])):
        url = _public_url(value)
        if url is None or _under_domain(urlsplit(url).hostname or "", _METADATA_HOSTS):
            continue
        parts = urlsplit(url)
        if parts.hostname == "arxiv.org" and parts.path.startswith("/abs/"):
            # The abstract page omits the results. The PDF names the same work.
            urls.append(url.replace("/abs/", "/pdf/", 1))
        doi = normalize_doi(url)
        if doi and (match := _NATURE_DOI.fullmatch(doi)):
            # The resolver often returns no text. The article link is part of the DOI.
            urls.append(f"https://www.nature.com/articles/{match[1]}")
        urls.append(url)
    return list(dict.fromkeys(urls))


def _is_partial(url: str, text: str) -> bool:
    """Tell whether a page can hold only an abstract or a short part of the work."""
    return len(text) < _FULL_TEXT_CHARS or bool(_ABSTRACT_PAGE.match(url))


def _link_key(url: str) -> tuple[str, str, str]:
    parts = urlsplit(url)
    return (parts.netloc.removeprefix("www."), parts.path.rstrip("/"), parts.query)


class TavilyWebAgent:
    """Search public pages and open originals of works found by the local tracks.

    Page content is untrusted. Records contain only verbatim passages without
    contact details or text addressed to a model.
    """

    name = "tavily-web"
    origin = Origin.WEB

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: TavilyWebClient | None = None,
        timeout_seconds: float = 45.0,
        max_excerpt_chars: int = 12_000,
    ) -> None:
        """Initialize a read-only client or accept a test double."""
        if client is None and not api_key:
            raise ResearchFailure(FailureCode.CONFIGURATION, "Die Websuche ist nicht konfiguriert.")
        self._client: TavilyWebClient = client or AsyncTavilyClient(api_key=api_key)
        self._timeout_seconds = timeout_seconds
        self._max_excerpt_chars = max_excerpt_chars
        self._usage: dict[str, WebUsage] = {}
        # Full public texts by unit and record, until the run collects them.
        self._texts: dict[str, dict[str, str]] = {}

    def drain_web_usage(self, unit_id: str) -> WebUsage:
        """Return and clear the account of one unit, also after a failure."""
        return self._usage.pop(unit_id, WebUsage())

    def drain_texts(self, unit_id: str) -> dict[str, str]:
        """Hand over the full texts behind selected passages and forget them.

        They allow a second look at the same page without another request. They are
        for the memory of one run and must not be stored, logged or published.
        """
        return self._texts.pop(unit_id, {})

    def _keep_text(self, record: EvidenceRecord, text: str) -> None:
        """Remember a text only if its record leaves something out."""
        if GAP in record.excerpt and record.research_unit_id:
            self._texts.setdefault(record.research_unit_id, {})[record.id] = text
            while len(self._texts) > _MAX_TEXT_UNITS:
                self._texts.pop(next(iter(self._texts)))

    def _account(self, unit_id: str) -> WebUsage:
        account = self._usage.setdefault(unit_id, WebUsage())
        while len(self._usage) > _MAX_ACCOUNTS:
            self._usage.pop(next(iter(self._usage)))
        return account

    async def _call(
        self,
        account: WebUsage,
        send: Callable[..., Awaitable[Mapping[str, Any]]],
        subject: str | list[str],
        **options: Any,
    ) -> list[Mapping[str, Any]]:
        """Send one request. A cancelled or failed one stays visible as unreported."""
        account.unreported_calls += 1
        try:
            response = await send(
                subject, include_usage=True, include_images=False, timeout=self._timeout_seconds, **options
            )
            usage = response.get("usage")
            credits = usage.get("credits") if isinstance(usage, Mapping) else None
            if isinstance(credits, (int, float)) and not isinstance(credits, bool) and credits >= 0:
                account.credits += credits
                account.unreported_calls -= 1
            results = response["results"]
            if not isinstance(results, list):
                raise TypeError("results")
        except Exception as exc:
            account.failed_calls += 1
            raise _failure(exc) from exc
        return [item for item in results if isinstance(item, Mapping)]

    async def _find(
        self, account: WebUsage, query: str, max_results: int, **options: Any
    ) -> list[Mapping[str, Any]]:
        account.search_calls += 1
        results = await self._call(
            account,
            self._client.search,
            _clip_query(query),
            max_results=max_results,
            include_answer=False,
            include_raw_content="text",
            exclude_domains=list(_EXCLUDED_HOSTS),
            **options,
        )
        return results[:max_results]

    async def search(self, unit: ResearchUnit, *, max_results: int) -> TrackResult:
        """Run one approved query and keep pages with readable, matching text."""
        preference: dict[str, Any] = {}
        # Prefer repositories, except when the query looks for counterevidence.
        if unit.relation is EvidenceRelation.CONTEXT:
            preference = {"include_domains": list(_ACADEMIC_HOSTS), "include_domains_mode": "prefer"}
        items = await self._find(
            self._account(unit.id), unit.question, max_results, search_depth="advanced", **preference
        )
        records: dict[str, EvidenceRecord] = {}
        for item in items:
            # Long pages take noticeable time and must not stall other searches.
            record = await asyncio.to_thread(self._search_record, item, unit)
            if record is not None:
                records.setdefault(record.url, record)
        return TrackResult(evidence=list(records.values()))

    def _search_record(self, item: Mapping[str, Any], unit: ResearchUnit) -> EvidenceRecord | None:
        url = _public_url(item.get("url"))
        if url is None:
            return None
        questions = [unit.question, unit.intent]
        for name, limitation in (
            ("raw_content", None),
            ("content", "Only a search excerpt was available, not the page."),
        ):
            text = item.get(name)
            if not isinstance(text, str) or not text.strip():
                continue
            text = screen(text)
            title = _site_title(item.get("title"), text)
            if title is None or not _readable(text):
                continue
            selection = focus(text, questions, max_chars=self._max_excerpt_chars)
            if _prose(selection, title) < 1:
                continue
            record = self._record(
                url,
                title,
                selection,
                [limitation] if limitation else [],
                published_at=TavilyEvidenceSource._parse_timestamp(item.get("published_date")),
                relation=unit.relation,
                research_unit_id=unit.id,
                origins=[Origin.WEB],
                work_key=work_key(url=url, title=title),
                metadata={
                    "provider": self.name,
                    "query": unit.question,
                    "score": item.get("score"),
                    "partial": name == "content" or _is_partial(url, text),
                    "doi": _page_doi(url, text),
                },
                notice=_marked(url, title),
            )
            self._keep_text(record, text)
            return record
        return None

    async def open(
        self, leads: Sequence[Lead], *, max_fallbacks: int = 0, questions: Sequence[str] = ()
    ) -> dict[str, EvidenceRecord]:
        """Open known works by link, then search for at most `max_fallbacks` titles.

        A link that yields only an abstract does not end the search for the full text.
        `questions` select passages here and are never sent.

        The account of the first lead's unit receives the usage of the whole call.
        """
        pending = {lead.key: lead for lead in leads[:_MAX_URLS]}
        opened: dict[str, EvidenceRecord] = {}
        if not pending:
            return opened
        account = self._account(leads[0].unit_id)
        failure: ResearchFailure | None = None
        answered = False
        queues = {key: iter(_candidate_urls(lead)) for key, lead in pending.items()}
        for _ in range(_EXTRACT_ROUNDS):
            batch = self._next_links(pending, queues, opened)
            if not batch:
                break
            urls = [url for url, _ in batch.values()]
            account.extract_calls += 1
            account.urls_requested += len(urls)
            try:
                items = await self._call(
                    account, self._client.extract, urls, extract_depth="basic", format="text"
                )
            except ResearchFailure as exc:
                failure = exc
                if exc.code is FailureCode.RATE_LIMITED or not exc.retryable:
                    break
                continue
            answered = True
            for item in items:
                url = _public_url(item.get("url"))
                # A page that was not requested cannot be tied to a work.
                link, candidates = batch.get(_link_key(url), ("", [])) if url else ("", [])
                account.urls_extracted += bool(link)
                for lead in candidates:
                    record = await asyncio.to_thread(
                        self._opened_record, lead, link, item, "link", questions
                    )
                    if record is not None:
                        self._prefer_full_text(opened, lead.key, record)
        stopped = failure is not None and (
            failure.code is FailureCode.RATE_LIMITED or not failure.retryable
        )
        remaining = [lead for key, lead in pending.items() if self._incomplete(opened, key)]
        for lead in remaining[: 0 if stopped else max(0, max_fallbacks)]:
            account.fallback_searches += 1
            author = lead.authors[0] if lead.authors else ""
            try:
                items = await self._find(
                    account,
                    f"{lead.title} {author}",
                    _FALLBACK_RESULTS,
                    search_depth="basic",
                    include_domains=list(_ACADEMIC_HOSTS),
                    include_domains_mode="prefer",
                )
            except ResearchFailure as exc:
                failure = exc
                break
            answered = True
            for item in items:
                record = await asyncio.to_thread(self._fallback_record, lead, item, questions)
                if record is not None:
                    self._prefer_full_text(opened, lead.key, record)
                if not self._incomplete(opened, lead.key):
                    break
        if failure is not None and not answered:
            raise failure
        return opened

    @classmethod
    def _incomplete(cls, opened: Mapping[str, EvidenceRecord], key: str) -> bool:
        return key not in opened or cls._rank(opened[key]) < (True, True)

    @staticmethod
    def _rank(record: EvidenceRecord) -> tuple[bool, bool]:
        """Prefer the study over a page of the same title, then its full text.

        A link of the lead names the study. A search by title also finds reports.
        """
        study = (
            record.metadata.get("opened_via") == "link"
            or record.assessment.source_kind in {SourceKind.ACADEMIC, SourceKind.PRIMARY}
            or publication_id(record.url) is not None
            # Repositories offer papers as files. News and blogs are web pages.
            or urlsplit(record.url).path.casefold().endswith(".pdf")
        )
        return study, not record.partial

    @classmethod
    def _prefer_full_text(
        cls, opened: dict[str, EvidenceRecord], key: str, record: EvidenceRecord
    ) -> None:
        if key not in opened or cls._rank(record) > cls._rank(opened[key]):
            opened[key] = record

    @classmethod
    def _next_links(
        cls,
        pending: Mapping[str, Lead],
        queues: Mapping[str, Iterator[str]],
        opened: Mapping[str, EvidenceRecord],
    ) -> dict[tuple[str, str, str], tuple[str, list[Lead]]]:
        """Take the next untried link of every work that is still closed."""
        batch: dict[tuple[str, str, str], tuple[str, list[Lead]]] = {}
        for key, lead in pending.items():
            url = next(queues[key], None) if cls._incomplete(opened, key) else None
            if url is not None:
                batch.setdefault(_link_key(url), (url, []))[1].append(lead)
        return batch

    def _fallback_record(
        self, lead: Lead, item: Mapping[str, Any], questions: Sequence[str]
    ) -> EvidenceRecord | None:
        """Accept a found page only as the work itself, not as a report about it."""
        url = _public_url(item.get("url"))
        if url is None or _under_domain(urlsplit(url).hostname or "", _METADATA_HOSTS):
            return None
        title = item.get("title")
        found = f"{_words(title)} " if isinstance(title, str) else ""
        if publication_id(url) != lead.key and not found.startswith(_words(lead.title) + " "):
            return None
        return self._opened_record(lead, url, item, "title_search", questions)

    def _opened_record(
        self, lead: Lead, url: str, item: Mapping[str, Any], via: str, questions: Sequence[str]
    ) -> EvidenceRecord | None:
        raw = item.get("raw_content")
        if not isinstance(raw, str) or not raw.strip():
            return None
        text = screen(raw)
        title = item.get("title")
        title = title if isinstance(title, str) else ""
        if not _readable(text) or not _same_work(lead, url, title, text):
            return None
        subjects = list(dict.fromkeys([lead.question, *questions, lead.title]))
        selection = focus(text, subjects, max_chars=self._max_excerpt_chars)
        if _prose(selection, lead.title) < 2:
            return None
        limitations = []
        partial = _is_partial(url, text)
        if partial:
            limitations.append("Only an abstract or a short page was available.")
        before, found, _ = _words(text[:_OPENING_CHARS]).partition(_words(lead.title))
        notice = _marked(url, title, linked=via == "link")
        if notice is None and found and _MARK_BEFORE.search(before.strip()):
            # The mark stands directly at the title of this work. Elsewhere on the page
            # it can belong to a work that is only cited or listed.
            notice = PublicationNotice(status=PublicationStatus.RETRACTED, source=NoticeSource.PAGE)
        if notice:
            limitations.append("The page marks this work as retracted or withdrawn.")
        record = self._record(
            url,
            lead.title,
            selection,
            limitations,
            research_unit_id=lead.unit_id,
            origins=list(lead.origins),
            work_key=lead.key,
            metadata={
                "provider": self.name,
                "opened_via": via,
                "partial": partial,
                "doi": _page_doi(url, text),
            },
            notice=notice,
        )
        if notice:
            record.assessment.credibility = Confidence.LOW
        else:
            self._keep_text(record, text)
        return record

    @staticmethod
    def _record(
        url: str, title: str, selection: Focus, limitations: list[str], **fields: Any
    ) -> EvidenceRecord:
        assessment = TavilyEvidenceSource._assess_source(url)
        if GAP in selection.text:
            limitations.append("Selected passages, not the full document.")
        if selection.removed_instructions:
            limitations.append("Text addressed to AI systems was removed.")
        assessment.limitations += limitations
        return EvidenceRecord(
            id=f"ev-{sha256(url.encode('utf-8')).hexdigest()[:20]}",
            title=title,
            url=url,
            excerpt=selection.text,
            assessment=assessment,
            **fields,
        )
