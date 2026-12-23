"""Read-only Tavily evidence adapter."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from hashlib import sha256
from typing import Any, Protocol
from urllib.parse import urlsplit

from tavily import AsyncTavilyClient  # type: ignore[import-untyped]

from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.domain import (
    Confidence,
    EvidenceRecord,
    EvidenceRelation,
    ResearchUnit,
    SourceAssessment,
    SourceKind,
)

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
