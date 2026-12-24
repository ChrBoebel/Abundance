"""Merge the results of all tracks into distinct works and choose what to read."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any, TypeVar

from abundance_research.application.contracts import (
    NoticeRegister,
    Screening,
    WorkCandidate,
)
from abundance_research.application.focus import terms
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.application.works import (
    WorkIndex,
    bare_title,
    is_marked_retracted,
    is_same_text,
    publication_id,
    share_printed_title,
    weightiest,
    with_printed_title,
    work_key,
)
from abundance_research.domain import (
    EvidenceRecord,
    EvidenceRelation,
    ExcludedWork,
    Lead,
    NoticeSource,
    Origin,
    PublicationNotice,
    PublicationStatus,
    ResearchUnit,
    SourceKind,
    TrackResult,
)

Item = TypeVar("Item")
MAX_CANDIDATES = 40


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


def _standing(record: EvidenceRecord) -> int:
    """Rank copies of one work: our note, any page, a scholarly abstract, its full text."""
    if _is_note(record):
        return 0
    scholarly = record.assessment.source_kind in {SourceKind.ACADEMIC, SourceKind.PRIMARY}
    if not scholarly and publication_id(record.url) is None:
        return 1
    return 2 if record.partial else 3


def _wants_full_text(record: EvidenceRecord, lead: Lead | None = None) -> bool:
    """Keep looking, because an abstract omits exact group values and conditions.

    Any page can carry the title of a study that it reports about. If a lead
    names the study itself, such a page does not replace it.
    """
    return _standing(record) in ({0, 1, 2} if lead else {0, 2})


def _admissible(record: EvidenceRecord) -> EvidenceRecord | None:
    """Reject records without identity, text or a safe link."""
    url = ResearchCapabilityPolicy.normalize_source_url(record.url)
    if not url or not record.id.strip() or not record.title.strip() or not record.excerpt.strip():
        return None
    return record.model_copy(update={"url": url})


class WorkSelection:
    """Rebuild the same selection from saved results in every graph step."""

    def __init__(
        self,
        units: Sequence[ResearchUnit],
        admitted: Sequence[EvidenceRecord],
        *,
        notices: NoticeRegister | None = None,
        excluded: Sequence[ExcludedWork] = (),
    ) -> None:
        """Register works that were already read or excluded, so no copy is read again."""
        self._units = {unit.id: unit for unit in units}
        # Every wording of a facet, because titles and questions differ in language.
        self._subjects: dict[str, set[str]] = defaultdict(set)
        for unit in units:
            self._subjects[unit.facet_id] |= terms(f"{unit.question} {unit.intent}")
        self._index = WorkIndex()
        self._ids = {record.id for record in admitted}
        self.candidates = Candidates()
        self._screening: Screening | None = None
        self._register = notices
        # Notices by work, whichever copy carries the DOI.
        self._notices: dict[str, list[PublicationNotice]] = defaultdict(list)
        self.excluded: dict[str, ExcludedWork] = {}
        for work in excluded:
            key = self._index.resolve(work.key, url=work.url or "", title=work.title)
            self._notices[key].append(work.notice)
            self.excluded[key] = work
        for record in admitted:
            # A page judged as a report must not stand for the study of the same name.
            key = (
                self._index.resolve(f"url:{record.url}", url=record.url)
                if record.secondary and _standing(record) == 1
                else self._index.resolve(record.work_key, url=record.url, title=record.title)
            )
            self.candidates.known[key] = record
            self._note_record(key, record)

    def _note(self, key: str, title: str, *identifiers: str | None) -> None:
        """Collect what one copy tells about the status of its work."""
        if self._register is not None and (found := self._register.find(*identifiers)):
            self._notices[key].append(found)
        if is_marked_retracted(title):
            self._notices[key].append(
                PublicationNotice(status=PublicationStatus.RETRACTED, source=NoticeSource.PAGE)
            )

    def _note_record(self, key: str, record: EvidenceRecord) -> None:
        if record.notice:
            self._notices[key].append(record.notice)
        self._note(key, "", record.work_key, record.url, record.metadata.get("doi"))

    def _noted(self, key: str, record: EvidenceRecord) -> EvidenceRecord:
        notice = weightiest(self._notices.get(key, []))
        return record if notice == record.notice else record.model_copy(update={"notice": notice})

    def exclude_retracted(self) -> list[ExcludedWork]:
        """Take every copy of a retracted work out, also one that was already read.

        Return the works that were not excluded before.
        """
        pool, added = self.candidates, []
        for key, notices in self._notices.items():
            notice = weightiest(notices)
            if notice is None or not notice.excludes:
                continue
            read = pool.known.get(key)
            groups: tuple[dict[str, Any], ...] = (pool.known, pool.records, pool.leads)
            copies = [copy for group in groups if (copy := group.pop(key, None))]
            if not copies:
                continue
            before = self.excluded.get(key)
            links = [link for c in copies for link in (c.urls if isinstance(c, Lead) else [c.url])]
            url = next(iter(links), None)
            self.excluded[key] = work = ExcludedWork(
                key=key,
                title=before.title if before else bare_title(copies[0].title),
                url=(before.url if before else None) or url,
                origins=_origins(before.origins if before else [], *(c.origins for c in copies)),
                notice=notice,
                evidence_id=read.id if read else before.evidence_id if before else None,
            )
            if before is None:
                added.append(work)
        return added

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
        self._merge_copies()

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
        self._merge_copies()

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
        is_new = key not in pool.known and key not in pool.records
        if is_new and (twin := self._twin(checked)) is not None:
            self._index.join(key, twin)
            self._notices[twin] += self._notices.pop(key, [])
            key, lead = twin, lead or pool.leads.pop(twin, None)
        self._note_record(key, checked)
        origins = _origins(checked.origins, lead.origins if lead else [])
        for group in (pool.known, pool.records):
            if existing := group.get(key):
                merged = _origins(existing.origins, origins)
                # A copy closer to the original replaces a note or a portal page,
                # but only until that copy was read and quoted.
                if group is pool.records:
                    other = checked
                    if _standing(checked) > _standing(existing):
                        self._ids.discard(existing.id)
                        if checked.id not in self._ids:
                            self._ids.add(checked.id)
                            other = existing
                            existing = checked.model_copy(update={"work_key": key})
                    existing = with_printed_title(existing, other)
                group[key] = existing.model_copy(update={"origins": merged})
                if group is pool.records:
                    self._keep_lead(group[key], lead)
                return
        if checked.id in self._ids:
            return
        self._ids.add(checked.id)
        pool.records[key] = checked.model_copy(update={"origins": origins, "work_key": key})
        self._keep_lead(pool.records[key], lead)

    def _twin(self, record: EvidenceRecord) -> str | None:
        """Find a known work with the same text or printed title under another link."""
        if _is_note(record):
            return None
        for group in (self.candidates.known, self.candidates.records):
            for key, other in group.items():
                if other is record or _is_note(other):
                    continue
                if other.secondary and _standing(record) > _standing(other):
                    continue
                if is_same_text(record.excerpt, other.excerpt) or (
                    # A page judged as a report prints the title of the study, too.
                    not other.secondary and share_printed_title(record, other)
                ):
                    return key
        return None

    def _merge_copies(self) -> None:
        """Merge works that only a later page has shown to be copies."""
        records = self.candidates.records
        for key, record in reversed(list(records.items())):
            if records.get(key) is record and self._twin(record) is not None:
                del records[key]
                self._ids.discard(record.id)
                self._add_record(record)

    def _keep_lead(self, record: EvidenceRecord, lead: Lead | None) -> None:
        """Keep looking for the full text of a work known by note or abstract."""
        if not _wants_full_text(record, lead):
            return
        unit = self._units[record.research_unit_id or ""]
        self.candidates.leads[record.work_key] = Lead(
            key=record.work_key,
            title=lead.title if lead else bare_title(record.title, record.url),
            # The page with the abstract would only return the same abstract.
            urls=[record.url] if _is_note(record) else [],
            origins=record.origins,
            unit_id=unit.id,
            question=unit.intent or unit.question,
        )
        if lead is not None:
            self._add_lead(lead)

    def _add_lead(self, lead: Lead) -> None:
        url = lead.urls[0] if lead.urls else ""
        key = self._index.resolve(lead.key, url=url, title=lead.title)
        self._note(key, lead.title, lead.key, lead.doi, *lead.urls)
        pool = self.candidates
        for group in (pool.known, pool.records):
            if existing := group.get(key):
                group[key] = existing.model_copy(
                    update={"origins": _origins(existing.origins, lead.origins)}
                )
                if group is pool.known or not _wants_full_text(existing, lead):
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

    def _off_topic(self, title: str, unit_id: str) -> bool:
        """Tell whether a title shares no word with any query of its facet.

        Search by meaning always returns its nearest texts, even unrelated ones.
        Such a title may still be relevant, so it only waits behind the others.
        """
        unit = self._units.get(unit_id)
        return unit is not None and not terms(title) & self._subjects[unit.facet_id]

    def unread(self) -> list[WorkCandidate]:
        """Describe every work that could be opened or read, without any text."""
        pool = self.candidates
        described = []
        for key in dict.fromkeys([*pool.records, *pool.leads]):
            record, lead = pool.records.get(key), pool.leads.get(key)
            described.append(
                WorkCandidate(
                    key=key,
                    title=record.title if record else lead.title if lead else "",
                    # With a lead, the study is the candidate and not the page found so far.
                    host=record.source_host if record and lead is None else "",
                    year=(
                        lead.year
                        if lead and lead.year
                        else record.published_at.year
                        if record and record.published_at
                        else None
                    ),
                )
            )
        return described[:MAX_CANDIDATES]

    def screen(self, screening: Screening) -> None:
        """Open and read only the chosen works, in the given order."""
        self._screening = screening

    def leads_to_open(self, attempted: set[str], limit: int) -> list[Lead]:
        """Choose screened studies, or else titles on the subject found most often."""
        waiting = [lead for key, lead in self.candidates.leads.items() if key not in attempted]
        if self._screening is not None:
            rank = {key: index for index, key in enumerate(self._screening.studies)}
            chosen = [lead for lead in waiting if lead.key in rank]
            return sorted(chosen, key=lambda lead: rank[lead.key])[: max(0, limit)]
        return sorted(
            waiting,
            key=lambda lead: (self._off_topic(lead.title, lead.unit_id), -len(lead.origins)),
        )[: max(0, limit)]

    def _reading_rank(self, record: EvidenceRecord) -> tuple[bool, bool, int]:
        unit = self._units[record.research_unit_id or ""]
        # A search for counterevidence keeps its freedom from host preferences.
        report = unit.relation is EvidenceRelation.CONTEXT and _standing(record) == 1
        return self._off_topic(record.title, unit.id), report, -len(record.origins)

    def works_to_read(self, limit: int) -> list[EvidenceRecord]:
        """Take screened studies first. Unused places stay empty.

        Without screening, alternate between facets and tracks.
        """
        limit = max(0, limit)
        if self._screening is not None:
            pool = self.candidates.records
            studies = [pool[key] for key in self._screening.studies if key in pool]
            reports = [pool[key] for key in self._screening.reports if key in pool]
            # Reports lead to studies in the follow-up round. They must not crowd
            # out studies, but may be all there is on a current question.
            chosen = [*studies, *(reports[: max(1, limit // 3)] if studies else reports)][:limit]
            return [self._noted(record.work_key, record) for record in chosen]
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
                    sorted(interleave(list(tracks.values())), key=self._reading_rank)
                    for tracks in rounds[number].values()
                ]
            )
        return [self._noted(record.work_key, record) for record in selected[:limit]]

    def known_works(self) -> list[EvidenceRecord]:
        """Return the works already read, with tracks that found them again."""
        return [self._noted(key, record) for key, record in self.candidates.known.items()]
