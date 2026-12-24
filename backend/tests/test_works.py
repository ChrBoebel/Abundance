import pytest

from abundance_research.application.works import (
    WorkIndex,
    bare_title,
    normalize_doi,
    publication_id,
    title_key,
    work_key,
)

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
