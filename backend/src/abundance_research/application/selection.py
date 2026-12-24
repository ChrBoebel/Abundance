"""Merge the results of all tracks into distinct works and choose what to read."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import TypeVar

from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.application.works import WorkIndex, work_key
from abundance_research.domain import (
    EvidenceRecord,
    Lead,
    Origin,
    ResearchUnit,
    TrackResult,
)

Item = TypeVar("Item")


@dataclass(slots=True)
class Candidates:
    """Distinct works in reading order. Works that were already read keep their record."""

    known: dict[str, EvidenceRecord] = field(default_factory=dict)
    records: dict[str, EvidenceRecord] = field(default_factory=dict)
    leads: dict[str, Lead] = field(default_factory=dict)


def interleave(groups: Sequence[Sequence[Item]]) -> list[Item]:
    """Take one item from each ranked list in turn."""
    return [item for rank in zip_longest(*groups) for item in rank if item is not None]


def _origins(*groups: Sequence[Origin]) -> list[Origin]:
    return list(dict.fromkeys(origin for group in groups for origin in group))


def _is_note(record: EvidenceRecord) -> bool:
    return record.text_basis == "paraphrase"


def _admissible(record: EvidenceRecord) -> EvidenceRecord | None:
    """Reject records without identity, text or a safe link."""
    url = ResearchCapabilityPolicy.normalize_source_url(record.url)
    if not url or not record.id.strip() or not record.title.strip() or not record.excerpt.strip():
        return None
    return record.model_copy(update={"url": url})


class WorkSelection:
    """Rebuild the same selection from saved results in every graph step."""

    def __init__(
        self, units: Sequence[ResearchUnit], admitted: Sequence[EvidenceRecord]
    ) -> None:
        """Register works that were already read, so no copy is read again."""
        self._units = {unit.id: unit for unit in units}
        self._index = WorkIndex()
        self._ids = {record.id for record in admitted}
        self.candidates = Candidates()
        for record in admitted:
            key = self._index.resolve(record.work_key, url=record.url, title=record.title)
            self.candidates.known[key] = record

    def add_results(self, results: Mapping[str, TrackResult]) -> None:
        """Merge search results by unit. The latest round and each first hit lead."""
        rounds: dict[int, list[list[EvidenceRecord | Lead]]] = defaultdict(list)
        for unit in self._units.values():
            if unit.id in results:
                found = results[unit.id]
                rounds[unit.round].append([*found.evidence, *found.leads])
        for number in sorted(rounds, reverse=True):
            for item in interleave(rounds[number]):
                if isinstance(item, Lead):
                    self._add_lead(item)
                else:
                    self._add_record(item)

    def add_opened(self, opened: Mapping[str, EvidenceRecord], leads: Sequence[Lead]) -> None:
        """Bind opened originals to their lead instead of trusting returned identity."""
        for lead in leads:
            record = opened.get(lead.key)
            unit = self._units.get(lead.unit_id)
            if record is None or unit is None:
                continue
            self._add_record(
                record.model_copy(
                    update={
                        "origins": lead.origins,
                        "work_key": lead.key,
                        "research_unit_id": unit.id,
                        "relation": unit.relation,
                    }
                )
            )

    def _add_record(self, record: EvidenceRecord) -> None:
        checked = _admissible(record)
        if checked is None:
            return
        key = self._index.resolve(
            checked.work_key or work_key(url=checked.url, title=checked.title),
            url=checked.url,
            title=checked.title,
        )
        pool = self.candidates
        lead = pool.leads.pop(key, None)
        origins = _origins(checked.origins, lead.origins if lead else [])
        for group in (pool.known, pool.records):
            if existing := group.get(key):
                merged = _origins(existing.origins, origins)
                # An original replaces our paraphrase of the same work, but only
                # until that paraphrase was read and quoted.
                if group is pool.records and _is_note(existing) and not _is_note(checked):
                    self._ids.discard(existing.id)
                    if checked.id not in self._ids:
                        self._ids.add(checked.id)
                        existing = checked.model_copy(update={"work_key": key})
                group[key] = existing.model_copy(update={"origins": merged})
                if lead is not None and _is_note(existing) and group is pool.records:
                    pool.leads[key] = lead.model_copy(update={"origins": merged})
                return
        if checked.id in self._ids:
            return
        self._ids.add(checked.id)
        pool.records[key] = checked.model_copy(update={"origins": origins, "work_key": key})
        if _is_note(checked):
            unit = self._units[checked.research_unit_id or ""]
            pool.leads[key] = Lead(
                key=key,
                title=checked.title,
                urls=[checked.url],
                origins=origins,
                unit_id=unit.id,
                question=unit.intent or unit.question,
            )
            if lead is not None:
                self._add_lead(lead)

    def _add_lead(self, lead: Lead) -> None:
        url = lead.urls[0] if lead.urls else ""
        key = self._index.resolve(lead.key, url=url, title=lead.title)
        pool = self.candidates
        for group in (pool.known, pool.records):
            if existing := group.get(key):
                group[key] = existing.model_copy(
                    update={"origins": _origins(existing.origins, lead.origins)}
                )
                if not _is_note(existing):
                    return
        known = pool.leads.get(key)
        if known is None and key not in pool.known:
            pool.leads[key] = lead.model_copy(update={"key": key})
        elif known is not None:
            pool.leads[key] = known.model_copy(
                update={
                    "origins": _origins(known.origins, lead.origins),
                    "doi": known.doi or lead.doi,
                    "authors": known.authors or lead.authors,
                    "year": known.year or lead.year,
                    "urls": list(dict.fromkeys([*known.urls, *lead.urls]))[:3],
                }
            )

    def leads_to_open(self, attempted: set[str], limit: int) -> list[Lead]:
        """Choose leads that several tracks found first, then keep search rank."""
        waiting = [lead for key, lead in self.candidates.leads.items() if key not in attempted]
        return sorted(waiting, key=lambda lead: -len(lead.origins))[: max(0, limit)]

    def works_to_read(self, limit: int) -> list[EvidenceRecord]:
        """Alternate between facets, and within each facet between the tracks."""
        rounds: dict[int, dict[str, dict[Origin, list[EvidenceRecord]]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(list))
        )
        for record in self.candidates.records.values():
            unit = self._units[record.research_unit_id or ""]
            rounds[unit.round][unit.facet_id][record.origins[0]].append(record)
        selected: list[EvidenceRecord] = []
        # Works for a named gap come before results left over from round one.
        for number in sorted(rounds, reverse=True):
            selected += interleave(
                [
                    sorted(interleave(list(tracks.values())), key=lambda item: -len(item.origins))
                    for tracks in rounds[number].values()
                ]
            )
        return selected[: max(0, limit)]

    def known_works(self) -> list[EvidenceRecord]:
        """Return the works already read, with tracks that found them again."""
        return list(self.candidates.known.values())
