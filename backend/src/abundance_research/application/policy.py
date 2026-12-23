"""Code-enforced limits for research scope and evidence admission."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.domain import (
    EvidenceRecord,
    EvidenceRelation,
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
    """Resource limits selected by the user-facing research mode."""

    max_units: int
    max_results_per_unit: int
    max_concurrency: int
    max_total_evidence: int


_MODE_LIMITS = {
    ResearchMode.QUICK: ResearchLimits(3, 3, 1, 9),
    ResearchMode.BALANCED: ResearchLimits(6, 5, 3, 30),
    ResearchMode.THOROUGH: ResearchLimits(10, 8, 5, 60),
}


class ResearchCapabilityPolicy:
    """Authorize research units and normalize untrusted source results."""

    def __init__(self, mode: ResearchMode) -> None:
        """Select immutable limits for one user-facing research mode."""
        self.mode = mode
        self.limits = _MODE_LIMITS[mode]

    def authorize_plan(self, plan: ResearchPlan) -> list[ResearchUnit]:
        """Convert a plan into a bounded, deduplicated set of read-only units."""
        units: list[ResearchUnit] = []
        seen: set[str] = set()

        candidates = [
            *(
                (question, "Test the central research objective", EvidenceRelation.CONTEXT)
                for question in plan.research_questions
            ),
            *(
                (question, "Look for evidence that could overturn the working answer", EvidenceRelation.CHALLENGES)
                for question in plan.falsification_questions
            ),
        ]

        for index, (question, purpose, relation) in enumerate(candidates):
            normalized = " ".join(question.split())[:500].rstrip()
            identity = normalized.casefold()
            if len(normalized) < 3 or identity in seen:
                continue
            seen.add(identity)
            units.append(
                ResearchUnit(
                    question=normalized,
                    purpose=purpose,
                    relation=relation,
                    priority=max(0, 100 - index),
                )
            )

        if not units:
            raise ResearchFailure(
                FailureCode.INVALID_INPUT,
                "Der Rechercheplan enthält keine ausführbare Evidenzfrage.",
            )
        # Keep plan order unless filling the budget would omit all counter-searches.
        selected = units[: self.limits.max_units]
        if all(unit.relation is not EvidenceRelation.CHALLENGES for unit in selected):
            challenge = next(
                (unit for unit in units if unit.relation is EvidenceRelation.CHALLENGES),
                None,
            )
            if challenge is not None:
                selected[-1] = challenge
        return selected

    def admit_evidence(self, records: list[EvidenceRecord]) -> list[EvidenceRecord]:
        """Reject invalid records, normalize URLs, and deduplicate source material."""
        admitted: list[EvidenceRecord] = []
        seen_urls: set[str] = set()
        seen_ids: set[str] = set()
        unit_counts: dict[str, int] = defaultdict(int)
        for record in records:
            # Multiple adapters can answer the same unit. Charge its shared
            # budget only for records that survive admission and deduplication.
            unit_id = record.research_unit_id
            if unit_id is not None and unit_counts[unit_id] >= self.limits.max_results_per_unit:
                continue
            if not record.id.strip() or record.id in seen_ids:
                continue
            normalized_url = self.normalize_source_url(record.url)
            if not normalized_url or normalized_url in seen_urls:
                continue
            if not record.excerpt.strip() or not record.title.strip():
                continue
            seen_urls.add(normalized_url)
            seen_ids.add(record.id)
            if unit_id is not None:
                unit_counts[unit_id] += 1
            admitted.append(record.model_copy(update={"url": normalized_url}))

        limit = self.limits.max_total_evidence
        if len(admitted) <= limit:
            return admitted

        # A full thorough run can produce 80 distinct hits for 60 places.
        # Take each unit's first valid hit before any second hit, and so on.
        # Ties follow dispatch order, independent of concurrent search latency.
        by_unit: dict[str | None, list[EvidenceRecord]] = defaultdict(list)
        for record in admitted:
            by_unit[record.research_unit_id].append(record)
        return [
            group[rank]
            for rank in range(max(map(len, by_unit.values())))
            for group in by_unit.values()
            if rank < len(group)
        ][:limit]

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
