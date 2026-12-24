"""Find candidate works in the bibliographic catalog, which holds no abstracts."""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

from abundance_research.adapters.local_corpus import (
    bibliographic_lead,
    index_terms,
    question_terms,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.domain import Lead, Origin, ResearchUnit, TrackResult
from abundance_research.observability import ArtifactKind, ArtifactRevision
from abundance_research.scholar import ScholarCatalog, is_identifier, search_terms

logger = logging.getLogger(__name__)

# The public search accepts the same number of terms.
_MAX_TERMS = 16
# Catalog search returns anything that shares one word. Opening a lead costs
# money, so it must match more of the query than that.
_MIN_COVERAGE = 0.5


def _relevant(paper: dict[str, Any], terms: list[str]) -> bool:
    title = set(index_terms(paper["title"]))
    about = title | set(
        index_terms(" ".join([*paper["authors"], *paper["keywords"], str(paper["year"])]))
    )
    matched = sum(term in about for term in terms)
    return (
        any(term in title for term in terms)
        and matched >= min(2, len(terms))
        and matched >= _MIN_COVERAGE * len(terms)
    )


class CatalogAgent:
    """Return bibliographic leads only. A title is never evidence."""

    name = "catalog"
    origin = Origin.CATALOG

    def __init__(self, catalog: ScholarCatalog) -> None:
        """Share the index that also serves the public search."""
        self._catalog = catalog

    def observability_artifacts(self, model_alias: str) -> tuple[ArtifactRevision, ...]:
        """Name the catalog generation once it is loaded."""
        version = self._catalog.version
        if not version:
            return ()
        return (ArtifactRevision(kind=ArtifactKind.DATASET, name=self.name, version=version),)

    async def search(self, unit: ResearchUnit, *, max_results: int) -> TrackResult:
        """Search in a worker thread and return only leads."""
        cancelled = threading.Event()
        try:
            leads = await asyncio.to_thread(self._leads, unit, max_results, cancelled)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except Exception as exc:
            logger.warning("Catalog search failed: %s", type(exc).__name__)
            raise ResearchFailure(
                FailureCode.CONFIGURATION, "Der lokale Katalog ist nicht verfügbar."
            ) from None
        return TrackResult(leads=leads)

    def _leads(self, unit: ResearchUnit, limit: int, cancelled: threading.Event) -> list[Lead]:
        if limit < 1:
            return []
        index = self._catalog.current()
        query = unit.question.strip()
        exact = is_identifier(query)
        if not exact:
            query = " ".join(search_terms(query)[:_MAX_TERMS])
        terms = question_terms(query)
        if cancelled.is_set() or not (exact or terms):
            return []
        leads: dict[str, Lead] = {}
        for paper in index.search(query, limit=min(50, limit * 4))["items"]:
            if exact or _relevant(paper, terms):
                lead = bibliographic_lead(
                    unit,
                    self.origin,
                    document_id=paper["id"],
                    title=paper["title"],
                    authors=paper["authors"],
                    year=paper["year"],
                    url=paper["url"],
                    doi=paper["doi"],
                )
                if lead is not None:
                    leads.setdefault(lead.key, lead)
        return list(leads.values())[:limit]
