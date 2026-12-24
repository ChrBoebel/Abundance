"""Choice between copies and order of opening and reading, with cases of the first live run."""

from itertools import permutations

import pytest

from abundance_research.application.contracts import Screening
from abundance_research.application.selection import WorkSelection
from abundance_research.domain import (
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


ABSTRACT = PUBMED.model_copy(update={"metadata": {"partial": True}})
LEAD = lead(TITLE, number=7).model_copy(update={"urls": ["https://doi.org/10.1000/7"]})


@pytest.mark.parametrize("found", list(permutations([ABSTRACT, LEAD])))
def test_a_work_known_by_its_abstract_is_still_opened(found) -> None:
    selection = select(*found)
    [wanted] = selection.leads_to_open(set(), 4)
    assert wanted.title.rstrip(".") == TITLE and "https://doi.org/10.1000/7" in wanted.urls
    full = page("full", TITLE, "https://doi.org/10.1000/7", SourceKind.ACADEMIC)
    selection.add_opened({wanted.key: full}, [wanted])
    assert [work.id for work in selection.works_to_read(8)] == ["full"]


def test_an_abstract_without_a_lead_is_searched_by_its_bare_title() -> None:
    [wanted] = select(
        ABSTRACT.model_copy(update={"title": f"{TITLE} - PubMed"})
    ).leads_to_open(set(), 4)
    assert (wanted.title, wanted.urls) == (TITLE, [])


def test_a_full_text_is_not_opened_again() -> None:
    assert select(PUBMED, LEAD).leads_to_open(set(), 4) == []


def test_screening_orders_works_and_leaves_places_empty() -> None:
    pages = [
        page(f"p{n}", f"Report {n} on hybrid work", f"https://p{n}.example.org/x", SourceKind.OTHER)
        for n in range(6)
    ]
    selection = select(*pages, lead(OFF_TOPIC, number=1), lead("Hybrid work trial", number=2))
    keys = {item.title: item.key for item in selection.unread()}
    named = [keys[item.title] for item in pages]
    selection.screen(
        Screening(studies=(keys["Hybrid work trial"], named[3], "unknown"), reports=tuple(named[:3]))
    )
    assert [item.title for item in selection.leads_to_open(set(), 4)] == ["Hybrid work trial"]
    # Two of six places at most go to reports, and nobody fills the others.
    assert [work.id for work in selection.works_to_read(6)] == ["p3", "p0", "p1"]
    # On a current question, reports may be all there is.
    selection.screen(Screening(reports=tuple(named[:5])))
    assert len(selection.works_to_read(8)) == 5


COPY = page("copy", TITLE, "https://newsletter.example.com/p/hybrid", SourceKind.OTHER)


@pytest.mark.parametrize("found", list(permutations([COPY, LEAD])))
def test_a_page_with_the_title_of_a_study_does_not_replace_it(found) -> None:
    selection = select(*found)
    [candidate] = selection.unread()
    # The host of the page would make the study itself look like a report.
    assert candidate.host == ""
    [wanted] = selection.leads_to_open(set(), 4)
    assert "https://doi.org/10.1000/7" in wanted.urls and COPY.url not in wanted.urls
    full = page("full", TITLE, "https://doi.org/10.1000/7", SourceKind.ACADEMIC)
    selection.add_opened({wanted.key: full}, [wanted])
    assert [work.id for work in selection.works_to_read(8)] == ["full"]
    # If the study cannot be opened, the page is still better than nothing.
    assert [work.id for work in select(*found).works_to_read(8)] == ["copy"]


def test_a_report_that_was_read_leaves_room_for_the_study_in_round_two() -> None:
    known = COPY.model_copy(update={"secondary": True, "work_key": LEAD.key})
    selection = WorkSelection(UNITS, [known])
    selection.add_results({"web": TrackResult(leads=[LEAD])})
    [wanted] = selection.leads_to_open(set(), 4)
    full = page("full", TITLE, "https://doi.org/10.1000/7", SourceKind.ACADEMIC)
    selection.add_opened({wanted.key: full}, [wanted])
    assert [work.id for work in selection.works_to_read(8)] == ["full"]
    assert [work.id for work in selection.known_works()] == ["copy"]


def test_the_same_text_under_two_titles_is_one_work() -> None:
    text = " ".join(f"word{n} in the abstract of this study" for n in range(30))
    first = PUBMED.model_copy(update={"excerpt": f"{text} More on one site."})
    second = page(
        "other", "A working paper under an earlier name", "https://ssrn.com/9", SourceKind.ACADEMIC
    ).model_copy(update={"excerpt": f"Posted here. {text}"})
    assert len(select(first, second).works_to_read(8)) == 1
    third = second.model_copy(update={"excerpt": "Another text " * 60})
    assert len(select(first, third).works_to_read(8)) == 2


def test_files_and_the_page_of_a_publisher_take_one_place() -> None:
    abstract = page("abstract", TITLE, "https://publisher.example.org/1", SourceKind.ACADEMIC)
    abstract.metadata["partial"] = True
    files = [
        page(name, title, f"https://{name}.example.edu/{name}.pdf", SourceKind.ACADEMIC).model_copy(
            update={"excerpt": f"{TITLE.upper()}\nText of {name}."}
        )
        for name, title in (("one", "bloom 2024 nature.pdf"), ("two", "Bloom et al. (2024)"))
    ]
    for order in permutations([abstract, *files]):
        [chosen] = select(*order).works_to_read(8)
        # The full text is read, under the title of the work and not a file name.
        assert chosen.id in {"one", "two"} and chosen.title == TITLE
    assert len(select(*files).works_to_read(8)) == 2


def test_a_copy_of_a_work_that_was_read_is_not_read_again() -> None:
    known = page(
        "known", TITLE, "https://publisher.example.org/1", SourceKind.ACADEMIC, work_key="doi:10.1000/1"
    )
    file = page("file", "bloom.pdf", "https://x.example.edu/1.pdf", SourceKind.ACADEMIC).model_copy(
        update={"excerpt": f"{TITLE}. Nicholas Bloom"}
    )
    selection = WorkSelection(UNITS, [known])
    selection.add_results({"web": TrackResult(evidence=[file])})
    assert selection.works_to_read(8) == []
    assert [work.id for work in selection.known_works()] == ["known"]


def portal_copies() -> list[EvidenceRecord]:
    """Return one study under three listed titles and a comment on it. No text helps."""
    listed = {
        "file": (TITLE, "https://example.university.edu/files/example%201999.pdf"),
        "owner": (f"{TITLE} | Ada B. Example", "https://example.university.edu/publications/1"),
        "entry": (
            f"ATLAS - EJ123456 - {TITLE}., Harbour Studies and Policy, 1999",
            "https://atlas.agency.org/?id=EJ123456",
        ),
        "comment": (
            f"ATLAS - EJ123457 - Comment on {TITLE}., Harbour Studies and Policy, 2000",
            "https://atlas.agency.org/?id=EJ123457",
        ),
    }
    pages = [page(name, *shown, SourceKind.ACADEMIC) for name, shown in listed.items()]
    for record in pages[1:]:
        record.metadata["partial"] = True
    return pages


def test_portal_pages_of_one_study_take_one_place_and_its_comment_another() -> None:
    for order in permutations(portal_copies()):
        # The full text stands for the study, whichever page was found first.
        assert {work.id for work in select(*order).works_to_read(8)} == {"file", "comment"}


def test_a_retraction_excludes_portal_copies_but_no_comment() -> None:
    notice = PublicationNotice(status=PublicationStatus.RETRACTED, source=NoticeSource.REGISTRY)
    for index in range(3):
        copies = portal_copies()
        copies[index] = copies[index].model_copy(update={"notice": notice})
        selection = select(*copies)
        assert len(selection.exclude_retracted()) == 1
        assert [work.id for work in selection.works_to_read(8)] == ["comment"]
