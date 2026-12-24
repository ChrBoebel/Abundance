"""Choice between copies and order of opening and reading, with cases of the first live run."""

from itertools import permutations

import pytest

from abundance_research.application.selection import WorkSelection
from abundance_research.domain import (
    EvidenceRecord,
    EvidenceRelation,
    Lead,
    Origin,
    ResearchUnit,
    SourceAssessment,
    SourceKind,
    TrackResult,
)

TITLE = "Hybrid working from home improves retention without damaging performance"
OFF_TOPIC = "Text-Guided Diverse Scene Interaction Synthesis by Disentangling Actions From Scenes"


def unit(origin: Origin, question: str, **fields) -> ResearchUnit:
    return ResearchUnit(
        **{
            "id": origin.value,
            "purpose": "Test the proposition",
            "question": question,
            "origin": origin,
            "facet_id": "facet",
            "intent": "Senkte das Homeoffice die Kündigungsquote?",
            **fields,
        }
    )


UNITS = [
    unit(Origin.CATALOG, "Bloom hybrid work retention"),
    unit(Origin.PASSAGES, "Working from home two days a week lowers attrition."),
    unit(Origin.WEB, "hybrid working trial Trip.com"),
]


def page(name: str, title: str, url: str, kind: SourceKind, **fields) -> EvidenceRecord:
    return EvidenceRecord(
        id=name,
        title=title,
        url=url,
        excerpt=f"Text of {name}.",
        assessment=SourceAssessment(source_kind=kind),
        origins=[Origin.WEB],
        research_unit_id="web",
        **fields,
    )


PUBMED = page(
    "pubmed", f"{TITLE}.", "https://pubmed.ncbi.nlm.nih.gov/38867040", SourceKind.ACADEMIC
)
PORTAL = page(
    "portal",
    f"{TITLE} · The Living Atlas",
    "https://www.thelivingatlas.io/sources/bloom-hybrid-2024",
    SourceKind.OTHER,
)
NOTE = page(
    "note",
    TITLE,
    "https://doi.org/10.1038/s41586-024-07500-2",
    SourceKind.SECONDARY,
    metadata={"text_basis": "paraphrase", "document_id": "note-bloom-2024"},
)


def lead(title: str, origins=(Origin.PASSAGES,), number: int = 1) -> Lead:
    return Lead(
        key=f"doi:10.1000/{number}",
        title=title,
        origins=list(origins),
        unit_id=origins[0].value,
        question="Senkte das Homeoffice die Kündigungsquote?",
    )


def select(*found: EvidenceRecord | Lead, units=UNITS) -> WorkSelection:
    selection = WorkSelection(units, [])
    selection.add_results(
        {
            "web": TrackResult(
                evidence=[item for item in found if isinstance(item, EvidenceRecord)],
                leads=[item for item in found if isinstance(item, Lead)],
            )
        }
    )
    return selection


@pytest.mark.parametrize("found", list(permutations([PUBMED, PORTAL, NOTE])))
def test_the_copy_closest_to_the_original_is_read_in_any_order(found) -> None:
    [work] = select(*found).works_to_read(8)
    assert (work.id, work.excerpt) == ("pubmed", "Text of pubmed.")


def test_a_copy_that_was_read_and_quoted_is_never_exchanged() -> None:
    selection = WorkSelection(UNITS, [PORTAL.model_copy(update={"work_key": "title:portal"})])
    selection.add_results({"web": TrackResult(evidence=[PUBMED])})
    assert selection.works_to_read(8) == []
    assert [work.id for work in selection.known_works()] == ["portal"]


def test_an_unrelated_title_waits_behind_leads_on_the_subject() -> None:
    selection = select(
        lead(OFF_TOPIC, [Origin.PASSAGES, Origin.CATALOG], 1),
        lead("Does Working from Home Work? Evidence from a Chinese Experiment", number=2),
        lead("Kündigungsquoten im Homeoffice", number=3),
    )
    assert [item.title.split()[0] for item in selection.leads_to_open(set(), 2)] == [
        "Does",
        "Kündigungsquoten",
    ]
    # A title can use other words for the same subject, so it is not discarded.
    assert selection.leads_to_open(set(), 3)[2].title == OFF_TOPIC


def test_likely_originals_are_read_before_other_pages() -> None:
    blog = page("blog", "Hybrid work pays off", "https://example.org/blog", SourceKind.OTHER)
    assert [work.id for work in select(blog, PUBMED).works_to_read(1)] == ["pubmed"]
    # The search for counterevidence keeps the order of the search engine.
    units = [*UNITS[:2], UNITS[2].model_copy(update={"relation": EvidenceRelation.CHALLENGES})]
    assert [work.id for work in select(blog, PUBMED, units=units).works_to_read(1)] == ["blog"]
