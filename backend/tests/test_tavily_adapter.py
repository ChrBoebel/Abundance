import pytest

from abundance_research.adapters.tavily import TavilyEvidenceSource
from abundance_research.domain import (
    Confidence,
    EvidenceRelation,
    ResearchUnit,
    SourceKind,
)


class FakeTavilyClient:
    def __init__(self) -> None:
        self.query = ""
        self.options: dict[str, object] = {}

    async def search(self, query: str, **kwargs: object) -> dict[str, object]:
        self.query = query
        self.options = kwargs
        return {
            "results": [
                {
                    "title": "Agency report",
                    "url": "https://agency.gov/reports/result",
                    "raw_content": "Direct official evidence",
                    "published_date": "2026-08-20T10:00:00Z",
                    "score": 0.92,
                },
                {"title": "Incomplete", "url": "https://example.org/missing"},
            ]
        }


@pytest.mark.asyncio
async def test_tavily_adapter_uses_one_read_only_bounded_search() -> None:
    client = FakeTavilyClient()
    source = TavilyEvidenceSource(client=client)
    unit = ResearchUnit(
        id="unit-1",
        question="Which official data tests the claim?",
        purpose="Find primary records",
        relation=EvidenceRelation.CHALLENGES,
    )

    records = await source.search(unit, max_results=2)

    assert client.query == unit.question
    assert client.options["max_results"] == 2
    assert client.options["include_images"] is False
    assert "include_domains" not in client.options
    assert "include_domains_mode" not in client.options
    assert len(records) == 1
    assert records[0].relation is EvidenceRelation.CHALLENGES
    assert records[0].assessment.source_kind is SourceKind.PRIMARY
    assert records[0].assessment.is_primary is True
    assert records[0].metadata["provider"] == "tavily"


@pytest.mark.asyncio
async def test_context_search_prefers_repositories_but_admits_other_domains() -> None:
    client = FakeTavilyClient()
    unit = ResearchUnit(
        question="Which studies estimated the effect?",
        purpose="Find published studies",
        relation=EvidenceRelation.CONTEXT,
    )
    records = await TavilyEvidenceSource(client=client).search(unit, max_results=2)

    assert client.options["include_domains_mode"] == "prefer"
    domains = client.options["include_domains"]
    assert isinstance(domains, list)
    assert {"arxiv.org", "pmc.ncbi.nlm.nih.gov", "zenodo.org"}.issubset(domains)
    assert "agency.gov" not in domains
    assert [record.url for record in records] == ["https://agency.gov/reports/result"]


@pytest.mark.parametrize(
    "url,kind",
    [
        ("https://vendor.example/docs/tutorial", SourceKind.OTHER),
        ("https://vendor.example/documentation/releases", SourceKind.OTHER),
        ("https://notarxiv.org/abs/123", SourceKind.OTHER),
        ("https://arxiv.org.example.net/abs/123", SourceKind.OTHER),
        ("https://pubmed.example.org/123", SourceKind.OTHER),
        ("https://agency.gov.example.org/data/values.csv", SourceKind.OTHER),
        ("https://agency.gov.uk.example.org/statistics/news", SourceKind.OTHER),
        ("https://agency.gov/press/releases", SourceKind.OTHER),
        ("https://agency.gov/data/", SourceKind.OTHER),
        ("https://agency.gov/data/../press", SourceKind.OTHER),
        ("http://agency.gov/data/report", SourceKind.OTHER),
        ("https://agency.gov:444/data/report", SourceKind.OTHER),
        ("https://faculty.university.edu/docs/lecture", SourceKind.ACADEMIC),
        ("https://arxiv.org/abs/2101.12345", SourceKind.ACADEMIC),
        ("https://www.nature.com/articles/comment", SourceKind.ACADEMIC),
        ("https://openreview.net/forum?id=1234", SourceKind.ACADEMIC),
        ("https://zenodo.org/records/1234", SourceKind.ACADEMIC),
        ("https://zenodo.org.example.com/records/1234", SourceKind.OTHER),
        ("https://pubmed.ncbi.nlm.nih.gov/123", SourceKind.ACADEMIC),
        ("https://pmc.ncbi.nlm.nih.gov/reports/analysis", SourceKind.ACADEMIC),
    ],
)
def test_host_or_path_alone_does_not_establish_primary_evidence(url: str, kind: SourceKind) -> None:
    assessment = TavilyEvidenceSource._assess_source(url)
    assert assessment.source_kind is kind
    assert assessment.is_primary is False
    assert assessment.credibility is Confidence.MEDIUM
    assert assessment.limitations


@pytest.mark.parametrize(
    "url,credibility",
    [
        ("https://agency.gov/reports/result", Confidence.MEDIUM),
        ("https://agency.gov/data/series/2025.csv", Confidence.HIGH),
        ("https://www.gov.uk/statistics/observations-2026", Confidence.HIGH),
        ("https://www.destatis.de/daten/2026.csv", Confidence.HIGH),
    ],
)
def test_official_data_and_reports_receive_different_confidence(
    url: str, credibility: Confidence
) -> None:
    assessment = TavilyEvidenceSource._assess_source(url)
    assert assessment.is_primary
    assert assessment.source_kind is SourceKind.PRIMARY
    assert assessment.credibility is credibility
    assert assessment.limitations


@pytest.mark.asyncio
async def test_malformed_links_do_not_drop_valid_hits_or_change_citation_identity() -> None:
    class MixedResults:
        async def search(self, query: str, **kwargs: object) -> dict[str, object]:
            urls = [
                "https://[broken",
                "https://agency.gov:invalid/data/a",
                "https://agency..gov/data/a",
                "https://agency%20name.gov/data/a",
                "https://agency.gov:0/data/a",
                "https://reader@agency.gov/data/a",
                "javascript:alert(1)",
                "https://agency.gov/\x00data/a",
                "https://agency.gov/data/" + "a" * 4000,
                "https://agency.gov/data/" + "€" * 800 + "?q=" + "€" * 800,
                "HTTPS://AGENCY.GOV:443/data/a?utm_source=feed#fragment",
                "https://agency.gov/data/a",
            ]
            return {
                "results": [
                    {"url": url, "title": "Observation", "raw_content": " ", "content": "Data"}
                    for url in urls
                ]
            }

    source = TavilyEvidenceSource(client=MixedResults())
    unit = ResearchUnit(question="Which data?", purpose="Look for evidence")
    records = await source.search(unit, max_results=12)

    assert len(records) == 2
    assert records[0].url == records[1].url == "https://agency.gov/data/a"
    assert records[0].id == records[1].id
    assert records[0].assessment.credibility is Confidence.HIGH
    assert records[0].excerpt == "Data"
