"""Code-enforced limits for search scope, reading and verification."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.domain import (
    Claim,
    EvidenceRelation,
    Origin,
    ResearchFacet,
    ResearchMode,
    ResearchPlan,
    ResearchUnit,
)

_TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
}


@dataclass(frozen=True, slots=True)
class ResearchLimits:
    """Resource limits of one run, selected by the user-facing mode.

    The counts are hard. Elapsed time and measured cost only stop optional work,
    because a run that already paid for evidence should still verify and publish.
    """

    max_facets: int
    max_gaps: int
    max_results_per_unit: int
    max_opened: int
    max_title_searches: int
    max_works: int
    max_claims: int
    max_pairs: int
    max_cost_usd: float
    max_seconds: float
    # Separate gates keep a slow provider from blocking the local tracks.
    local_concurrency: int = 2
    web_concurrency: int = 4
    model_concurrency: int = 6

    @property
    def max_web_searches(self) -> int:
        """Return the number of web queries in both rounds."""
        return self.max_facets + self.max_gaps

    @property
    def first_round_works(self) -> int:
        """Keep a quarter of the reading budget for the follow-up round."""
        return self.max_works - self.max_works // 4

    @property
    def first_pass_pairs(self) -> int:
        """Keep a quarter of the verification budget for repaired claims."""
        return self.max_pairs - self.max_pairs // 4


_MODE_LIMITS = {
    ResearchMode.QUICK: ResearchLimits(3, 2, 4, 4, 2, 8, 5, 8, 0.05, 150),
    ResearchMode.BALANCED: ResearchLimits(4, 4, 5, 8, 4, 14, 8, 16, 0.15, 240),
    ResearchMode.THOROUGH: ResearchLimits(6, 6, 6, 14, 6, 24, 12, 26, 0.40, 420),
}


def _query(value: str) -> str:
    return " ".join(value.split())[:500].rstrip()


class ResearchCapabilityPolicy:
    """Authorize search queries and admit untrusted source results."""

    def __init__(self, mode: ResearchMode) -> None:
        """Select immutable limits for one user-facing research mode."""
        self.mode = mode
        self.limits = _MODE_LIMITS[mode]

    def authorize_facets(self, plan: ResearchPlan) -> list[ResearchFacet]:
        """Select bounded, distinct facets and always keep one counter-search."""
        proposed = plan.facets or [
            ResearchFacet(question=question[:500], relation=relation)
            for questions, relation in (
                (plan.research_questions, EvidenceRelation.CONTEXT),
                (plan.falsification_questions, EvidenceRelation.CHALLENGES),
            )
            for question in questions
            if len(_query(question)) >= 3
        ]
        facets = self._distinct(proposed, set())
        if not facets:
            raise ResearchFailure(
                FailureCode.INVALID_INPUT,
                "Der Rechercheplan enthält keine ausführbare Evidenzfrage.",
            )
        # Keep plan order unless filling the budget would omit all counter-searches.
        selected = facets[: self.limits.max_facets]
        if all(facet.relation is not EvidenceRelation.CHALLENGES for facet in selected):
            challenge = next(
                (facet for facet in facets if facet.relation is EvidenceRelation.CHALLENGES),
                None,
            )
            if challenge is not None:
                selected[-1] = challenge
        return selected

    def authorize_gaps(
        self, gaps: Sequence[ResearchFacet], searched: Sequence[ResearchFacet]
    ) -> list[ResearchFacet]:
        """Admit follow-up questions that were not searched before."""
        seen = {facet.question.casefold() for facet in searched}
        return self._distinct(gaps, seen)[: self.limits.max_gaps]

    @staticmethod
    def _distinct(facets: Sequence[ResearchFacet], seen: set[str]) -> list[ResearchFacet]:
        distinct = []
        for facet in facets:
            question = _query(facet.question)
            if len(question) < 3 or question.casefold() in seen:
                continue
            seen.add(question.casefold())
            distinct.append(facet.model_copy(update={"question": question}))
        return distinct

    def plan_units(
        self, facets: Sequence[ResearchFacet], origins: Sequence[Origin], *, round: int
    ) -> list[ResearchUnit]:
        """Give every search track its own query for every facet."""
        units = []
        for index, facet in enumerate(facets):
            for origin in origins:
                query = _query(facet.queries.get(origin, ""))
                units.append(
                    ResearchUnit(
                        question=query if len(query) >= 3 else facet.question,
                        purpose=(
                            "Look for evidence that could overturn the working answer"
                            if facet.relation is EvidenceRelation.CHALLENGES
                            else "Test the central research objective"
                        ),
                        relation=facet.relation,
                        priority=max(0, 100 - index),
                        origin=origin,
                        facet_id=facet.id,
                        round=round,
                        intent=facet.question,
                    )
                )
        return units

    def bound_claims(self, claims: Sequence[Claim]) -> list[Claim]:
        """Keep only as many citations as the first verification pass can check.

        Every claim gets its first source before any claim gets a second one.
        """
        selected = list(claims[: self.limits.max_claims])
        kept: list[list[str]] = [[] for _ in selected]
        remaining = self.limits.first_pass_pairs
        for rank in range(max((len(claim.evidence_ids) for claim in selected), default=0)):
            for position, claim in enumerate(selected):
                if remaining and rank < len(claim.evidence_ids):
                    kept[position].append(claim.evidence_ids[rank])
                    remaining -= 1
        return [
            claim.model_copy(update={"evidence_ids": ids})
            for claim, ids in zip(selected, kept, strict=True)
        ]

    @staticmethod
    def normalize_source_url(url: str) -> str | None:
        """Allow HTTP(S) evidence URLs and remove fragments and tracking parameters."""
        try:
            parts = urlsplit(url.strip())
            port = parts.port
        except ValueError:
            return None
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or any(char.isspace() or char in '<>"\\' for char in url.strip())
        ):
            return None

        filtered_query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.casefold().startswith("utm_") and key.casefold() not in _TRACKING_PARAMETERS
        ]
        host = parts.hostname.casefold()
        if ":" in host:
            host = f"[{host}]"
        if port is not None and (parts.scheme, port) not in {("http", 80), ("https", 443)}:
            host = f"{host}:{port}"
        return urlunsplit(
            (
                parts.scheme.casefold(),
                host,
                parts.path or "/",
                urlencode(filtered_query, doseq=True),
                "",
            )
        )
