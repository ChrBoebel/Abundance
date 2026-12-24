from urllib.parse import quote

import pytest

from abundance_research.application.works import (
    WorkIndex,
    bare_title,
    doi_url,
    normalize_doi,
    publication_id,
    share_printed_title,
    title_key,
    work_key,
    works_of,
)
from abundance_research.domain import EvidenceRecord

TITLE = "Hybrid working from home improves retention without damaging performance"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("10.1038/S41586-024-07500-2", "10.1038/s41586-024-07500-2"),
        ("https://doi.org/10.1038/s41586-024-07500-2", "10.1038/s41586-024-07500-2"),
        ("https://dx.doi.org/10.1000%2Fabc", "10.1000/abc"),
        ("doi: 10.1000/abc", "10.1000/abc"),
        ("10.1000", None),
        ("https://example.org/10.1000/abc", None),
        ("", None),
        (None, None),
    ],
)
def test_doi_notations(value, expected) -> None:
    assert normalize_doi(value) == expected


@pytest.mark.parametrize(
    ("link", "name"),
    [
        ("https://doi.org/10.1234/Fog?utm_source=abc", "10.1234/fog"),
        ("https://doi.org/10.1234/fog#reference", "10.1234/fog"),
        ("https://dx.doi.org/10.1234%2Ffog?a=1&b=2#reference", "10.1234/fog"),
        # An encoded sign belongs to the name, a plain one ends the path.
        ("https://doi.org/10.1234/a%23b?utm_source=abc", "10.1234/a#b"),
        ("https://doi.org/10.1234/a%3Fb#reference", "10.1234/a?b"),
        ("https://doi.org/10.1234/a#b", "10.1234/a"),
        # Links are decoded once.
        ("https://doi.org/10.1234/a%2523b", "10.1234/a%23b"),
        ("https://doi.org/10.1234/a%252Fb", "10.1234/a%2fb"),
        ("https://doi.org/10.1234%252Ffog", None),
        ("https://doi.org/?doi=10.1234/fog", None),
        ("https://doi.org/#10.1234/fog", None),
        ("https://doi.org/", None),
    ],
)
def test_only_the_path_of_a_link_names_the_work(link, name) -> None:
    assert normalize_doi(link) == name
    assert publication_id(link) == (f"doi:{name}" if name else None)


@pytest.mark.parametrize("name", ["10.1234/a#b", "10.1234/a?b", "10.1234/a%23b", "10.1234/a%2523b"])
def test_a_bare_name_keeps_its_signs_and_matches_its_link(name) -> None:
    link = doi_url(name)
    assert link == f"https://doi.org/{quote(name)}"
    for value in (name, f"doi:{name}", link, normalize_doi(link)):
        assert normalize_doi(value) == name
    assert work_key(doi=name) == work_key(url=link) == f"doi:{name}"
    assert work_key(doi=name) != work_key(doi="10.1234/a")


def test_a_link_keeps_the_other_signs_of_a_name() -> None:
    name = "10.1002/(sici)1-2(1999)3:4+5;6_7"
    assert doi_url(name) == f"https://doi.org/{name}"


@pytest.mark.parametrize("times", [2, 3, 5000])
def test_a_value_encoded_more_than_once_is_no_doi(times) -> None:
    assert normalize_doi(f"10.1000%{'25' * (times - 1)}2Fabc") is None


def test_a_value_encoded_as_a_whole_is_still_read() -> None:
    assert normalize_doi("10.1000%2Fabc") == "10.1000/abc"
    assert normalize_doi("https%3A%2F%2Fdoi.org%2F10.1000%2Fabc") == "10.1000/abc"


def test_versions_and_resolvers_name_the_same_work() -> None:
    preprint = {
        publication_id(url)
        for url in (
            "https://arxiv.org/abs/2302.06590",
            "https://arxiv.org/pdf/2302.06590v2.pdf",
            "https://doi.org/10.48550/arXiv.2302.06590",
        )
    }
    assert preprint == {"arxiv:2302.06590"}
    assert work_key(doi="10.48550/arXiv.2302.06590") == "arxiv:2302.06590"
    assert (
        work_key(url="https://www.nature.com/articles/s41586-024-07500-2")
        == work_key(doi="10.1038/s41586-024-07500-2")
        == "doi:10.1038/s41586-024-07500-2"
    )


def test_title_key_cuts_site_names_but_keeps_parts_of_a_series() -> None:
    assert title_key(f"{TITLE} | Nature") == title_key(f"[PDF] {TITLE} - PubMed") == title_key(TITLE)
    series = "A long study of remote work in large firms"
    assert title_key(f"{series} - Part 1") != title_key(f"{series} - Part 2")
    assert title_key("Remote work") is None


def test_title_key_cuts_the_name_of_the_site_that_shows_the_page() -> None:
    portal = "https://www.thelivingatlas.io/sources/bloom-hybrid-2024"
    shown = f"{TITLE} · The Living Atlas"
    assert title_key(shown, portal) == title_key(f"{TITLE}.") == title_key(TITLE)
    # Another host does not turn the same words into a site name.
    assert title_key(shown, "https://example.org/a") != title_key(TITLE)
    assert title_key(shown, "https://[broken") != title_key(TITLE)
    # Only the last part can be a site name.
    assert title_key(f"Remote work - {TITLE} - PubMed") == title_key(f"Remote work - {TITLE}")


def test_a_press_report_with_its_own_title_stays_another_document() -> None:
    url = "https://news.stanford.edu/stories/2024/06/hybrid-work-is-a-win-win-win"
    title = "Study finds hybrid work benefits companies and employees | Stanford Report"
    assert work_key(url=url, title=title) != work_key(title=TITLE)


def test_key_prefers_an_identifier_then_a_specific_title_then_the_link() -> None:
    assert work_key(doi="10.1000/abc", title=TITLE) == "doi:10.1000/abc"
    assert work_key(url="https://example.org/a", title=TITLE) == work_key(title=TITLE)
    assert work_key(title=TITLE, year=2023) != work_key(title=TITLE, year=2024)
    assert work_key(url="https://example.org/a", title="Remote work") == "url:https://example.org/a"


def test_index_joins_a_lead_and_a_page_that_share_only_the_title() -> None:
    index = WorkIndex()
    doi = index.resolve("doi:10.1038/s41586-024-07500-2", title=TITLE)
    page = "https://example.org/repository/42"

    assert index.resolve(work_key(url=page, title=TITLE), url=page, title=TITLE) == doi
    # The link now identifies the work too, even under another title.
    assert index.resolve(f"url:{page}", url=page, title="Download") == doi
    assert index.resolve("doi:10.1000/other", title="Remote work") == "doi:10.1000/other"


def test_malformed_links_have_no_identity() -> None:
    assert publication_id("https://[broken") is None
    assert publication_id("https://example.org/abs/2302.06590") is None


def test_a_list_of_authors_is_no_part_of_the_title() -> None:
    title = "Does Fog Slow Work? Evidence from a Northern Harbour"
    authors = "Ada van Example, Bo Sample, Carl John O'Test"
    for shown in (
        f"{title} by {authors} :: SSRN",
        f"{title} by Ada Example and Bo Sample",
        f"{title} by {authors} et al.",
    ):
        assert title_key(shown, "https://papers.ssrn.com/1") == title_key(title)
    # A single name or a lower-case continuation can belong to the title.
    for whole in ("A study of the novels by Jane Austen", "Work accidents by season, place and age"):
        assert bare_title(whole) == whole


STUDY = "Night shifts and accidents among crane crews in northern harbours"


def listed(name: str, title: str, text: str) -> EvidenceRecord:
    return EvidenceRecord(id=name, title=title, url=f"https://{name}.example.org/x", excerpt=text)


PUBLISHER = listed("publisher", f"{STUDY} | Publisher", "Abstract. We studied crews in a trial.")
FILE = listed("file", "example 1999 JHS 21(2).pdf", f"Harbour Studies, 21(2)\n{STUDY.upper()}*\nA. Example")


@pytest.mark.parametrize(
    ("title", "text", "same"),
    [
        ("example 1999 JHS 21(2).pdf", f"Harbour Studies\n{STUDY.upper()}*\nA. Example", True),
        # Files break words at the end of a line.
        ("Example (1999)", STUDY.replace("accidents", "acci-\ndents"), True),
        # Works about the study print its title as well.
        ("other 2001.pdf", f"Comment on {STUDY}\nB. Sample", False),
        ("other 2001.pdf", f"{STUDY}: A Replication\nB. Sample", False),
        ("Longer rest for harbour crews", f"Longer rest for harbour crews. As {STUDY} showed", False),
        ("other 2001.pdf", "An unrelated text. " * 60 + STUDY, False),
    ],
)
def test_a_file_is_known_by_the_title_that_it_prints(title, text, same) -> None:
    file = listed("file", title, text)
    assert share_printed_title(PUBLISHER, file) is share_printed_title(file, PUBLISHER) is same


def test_the_name_of_a_series_makes_no_copies() -> None:
    volume = listed("volume", "Journal of Harbour Studies, Volume 21, Issue 2", "Contents")
    article = listed("a", "a.pdf", "Journal of Harbour Studies, Volume 21, Issue 2. Tides")
    assert not share_printed_title(volume, article)


def test_two_files_are_linked_by_the_page_that_names_both() -> None:
    second = listed("scan", "Example (1999)", f"{STUDY}\nExample")
    other = listed("other", "Ropes and winches in the harbours of the south", "Ropes.")
    works = works_of([FILE, second, other, PUBLISHER])
    assert works["file"] == works["scan"] == works["publisher"] != works["other"]
    # Without that page nothing proves that both files are the same work.
    assert len(set(works_of([FILE, second]).values())) == 2


OWNER_PAGE = "https://example.university.edu/publications/night-shifts"
CATALOG_PAGE = "https://atlas.agency.org/?id=EJ123456"


@pytest.mark.parametrize(
    ("shown", "url"),
    [
        (f"{STUDY} | Ada B. Example", OWNER_PAGE),
        (f"{STUDY} | Ada Example", "https://www.adaexample.org/night"),
        (f"ATLAS - EJ123456 - {STUDY}., Harbour Studies and Policy, 1999", CATALOG_PAGE),
        (f"ATLAS - EJ123456 - {STUDY}., Harbour Studies, 1999-Sep", CATALOG_PAGE),
        (f"ATLAS - ED123456 - {STUDY}", CATALOG_PAGE),
    ],
)
def test_what_a_portal_adds_to_a_title_is_cut(shown, url) -> None:
    assert title_key(shown, url) == title_key(STUDY)
    # The same words on another site prove nothing.
    assert title_key(shown, "https://other.example.com/1") != title_key(STUDY)


@pytest.mark.parametrize(
    ("shown", "url"),
    [
        # Comments, replies and marked copies are works or signs of their own.
        (f"Comment on {STUDY} | Ada B. Example", OWNER_PAGE),
        (f"{STUDY}: A Reply | Ada B. Example", OWNER_PAGE),
        (f"ATLAS - EJ123457 - {STUDY}: Comment., Harbour Studies, 2000", CATALOG_PAGE),
        (f"ATLAS - EJ123457 - Retracted: {STUDY}., Harbour Studies, 2000", CATALOG_PAGE),
        # So are a subtitle and a similar title.
        (f"{STUDY}: Further Evidence | Ada B. Example", OWNER_PAGE),
        (f"{STUDY} - Ada Example", OWNER_PAGE),
        (f"{STUDY} | Evidence From Example", OWNER_PAGE),
        (f"{STUDY} | Reply Example", OWNER_PAGE),
        (f"{STUDY.replace('northern', 'southern')} | Ada B. Example", OWNER_PAGE),
        (f"ATLAS - EJ123457 - {STUDY.replace('accidents', 'sleep')}., Harbour Studies, 1999", CATALOG_PAGE),
        # Another person, or a list of places that ends in a year.
        (f"{STUDY} | Bo Sample", OWNER_PAGE),
        (f"{STUDY}, Hull, Bergen, 1999", CATALOG_PAGE),
        (f"ATLAS - ED123457 - {STUDY}, Hull, Bergen, 1999", CATALOG_PAGE),
        # Without a journal it can be a yearly report.
        (f"ATLAS - ED123457 - {STUDY}., 1999", CATALOG_PAGE),
    ],
)
def test_other_works_with_similar_titles_stay_apart(shown, url) -> None:
    assert title_key(shown, url) != title_key(STUDY)
