import json
import math
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from abundance_research.scholar import (
    Scholar,
    ScholarCatalog,
    is_identifier,
    scholar_router,
)
from abundance_research.scholar_eval import metrics
from abundance_research.scholar_index import build, find_prepared, generation
from abundance_research.scholar_vectors import Vectors


def make_paper(i, title, *, refs=(), oa=None, citations=None, field="Biology"):
    return {
        "id": f"W{i}",
        "title": title,
        "year": 2018 + i,
        "doi": f"10.1000/test.{i}",
        "authors": ["Zoë Chan"],
        "url": f"https://doi.org/10.1000/test.{i}",
        "venue": "Research",
        "source": "OpenAlex",
        "field": field,
        "openAccess": oa,
        "citations": citations,
        "references": list(refs),
        "keywords": ["Science"],
    }


PAPERS = [
    make_paper(1, "Protein folding", refs=["W2", "W9", "W1"], citations=3),
    make_paper(2, "Protein structure", citations=42, oa=True),
    make_paper(3, "Protein folding methods", refs=["W1"], oa=False),
    make_paper(4, "Energy transition", oa=True, field="Energy", citations=7),
]
SEARCH = "/api/v1/scholar/search"
PAPER = "/api/v1/scholar/paper"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    (tmp_path / "sample.jsonl").write_text("\n".join(map(json.dumps, PAPERS)))
    app = FastAPI()
    app.include_router(scholar_router(tmp_path))
    return TestClient(app)


def test_pagination_filters_sort_and_refresh(client, tmp_path):
    result = client.get(SEARCH, params={"offset": 1, "limit": 1}).json()
    assert result == {
        "items": [PAPERS[3]],
        "total": 4,
        "size": 4,
        "fields": ["Biology", "Energy"],
        "method": "hybrid",
        "notices": {"available": True, "as_of": "2026-12-23"},
    }
    assert client.get(SEARCH, params={"sort": "year"}).json()["items"] == PAPERS[::-1]
    result = client.get(SEARCH, params={"sort": "citations"}).json()
    assert result["items"][-1] == PAPERS[2]
    for method in ["lexical", "hybrid"]:
        filters = {
            "q": "protein",
            "oa": True,
            "field": "Biology",
            "since": 2020,
            "method": method,
        }
        page = client.get(SEARCH, params=filters).json()
        assert page["items"] == [PAPERS[1]]
        assert page["method"] == method
        assert (
            client.get(SEARCH, params={**filters, "since": 2021}).json()["total"] == 0
        )
    assert client.get(SEARCH, params={"oa": False}).json()["items"] == [PAPERS[2]]
    (tmp_path / "works.jsonl").write_text(json.dumps(PAPERS[1]))
    assert client.get(SEARCH).json()["items"] == [PAPERS[1]]


def test_persistent_index_and_vector_retrieval(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    path = Path(__file__).parents[1] / "data/sample.jsonl"
    directory = build(path, generation(path))
    assert directory == build(path, generation(path))
    index = Scholar(directory)
    lexical = index.search("fossil fuels", method="lexical")
    hybrid = index.search("fossil fuels", method="hybrid")
    assert hybrid["total"] > lexical["total"]
    assert index.search("attention is all you need")["items"][0]["id"] == "W2626778328"


def test_identifiers_bm25_and_unsupported_syntax(client):
    for query in [
        "W1",
        "https://openalex.org/W1",
        "10.1000/TEST.1",
        "https://doi.org/10.1000/test.1",
    ]:
        assert client.get(SEARCH, params={"q": query}).json()["items"] == [PAPERS[0]]
    assert client.get(SEARCH, params={"q": "Zoe"}).json()["total"] == 4
    for query in ['"* OR ((( -*', "unknownword", "title:(*", "AND OR"]:
        assert client.get(SEARCH, params={"q": query}).json()["total"] == 0
    lexical = client.get(SEARCH, params={"q": "folding", "method": "lexical"}).json()
    assert lexical["total"] == 2


def test_doi_links_ignore_only_a_raw_query_and_fragment(client, tmp_path):
    dois = ["10.1000/test.1", "10.1000/a?b", "10.1000/a#b", "10.1000/a%23b"]
    papers = [
        {**paper, "doi": doi, "url": "https://doi.org/" + quote(doi)}
        for paper, doi in zip(PAPERS, dois, strict=True)
    ]
    (tmp_path / "sample.jsonl").write_text("\n".join(map(json.dumps, papers)))

    def found(query):
        response = client.get(SEARCH, params={"q": query})
        assert response.status_code == 200, query
        return [paper["doi"] for paper in response.json()["items"]]

    for paper in papers:
        for suffix in [
            "",
            "?utm_source=abc#reference",
            "#reference",
            "?",
            "?doi=10.1000/test.2",
        ]:
            assert found(paper["url"] + suffix) == [paper["doi"]]
        assert found(paper["doi"]) == found("doi:" + paper["doi"]) == [paper["doi"]]
    for query in [
        "10.1000/test.1?utm_source=abc",
        "doi:10.1000/test.1#reference",
        "https://doi.org/10.1000/test.1%3Futm_source=abc",
        "https://doi.org/10.1000/test.1%23reference",
        "https://doi.org/10.1000/a%253Fb",
    ]:
        assert is_identifier(query)
        assert found(query) == []
    for query in [
        "https://doi.org/?doi=10.1000/test.1",
        "https://doi.org/#10.1000/test.1",
        "https://doi.org/%3F10.1000/test.1",
    ]:
        assert not is_identifier(query)


def test_doi_urls_decode_once_and_count_as_one_identifier(client, tmp_path):
    dois = [
        "10.1002/(sici)1097-0266(199708)18:7<509::aid-smj882>3.0.co;2-z",
        "10.1000/a+b<c>",
        "10.1000/a+b%3cc%3e",
        "10.1000/nai\u0308ve",
    ]
    papers = [
        {**paper, "doi": doi, "url": "https://doi.org/" + quote(doi, safe="/:;()")}
        for paper, doi in zip(PAPERS, dois, strict=True)
    ]
    (tmp_path / "works.jsonl").write_text("\n".join(map(json.dumps, papers)))
    for paper in papers:
        for query in [paper["url"], paper["doi"], "doi: " + paper["doi"]]:
            result = client.get(SEARCH, params={"q": query})
            assert result.status_code == 200
            assert result.json()["items"] == [paper]
    query = "HTTP://DX.DOI.ORG/10.1000%2FA+B%3CC%3E"
    assert client.get(SEARCH, params={"q": query}).json()["items"] == [papers[1]]


def test_decomposed_unicode_stays_within_a_word(client, tmp_path):
    paper = make_paper(1, "Naïve Bayes")
    (tmp_path / "works.jsonl").write_text(json.dumps(paper))
    for query in ["Nai\u0308ve", '"Nai\u0308ve Bayes"']:
        result = client.get(SEARCH, params={"q": query, "method": "lexical"}).json()
        assert result["items"] == [paper]


@pytest.mark.parametrize("method", ["lexical", "hybrid"])
def test_quoted_phrases_use_only_contiguous_index_tokens(client, method, monkeypatch):
    def unexpected_vector_search(*args):
        pytest.fail("Quoted searches must skip vector retrieval")

    monkeypatch.setattr(Vectors, "similarities", unexpected_vector_search)

    def matches(query):
        return client.get(SEARCH, params={"q": query, "method": method}).json()["total"]

    for query in ['"Protein folding"', "  „protein folding“  ", "“PROTEIN folds”"]:
        assert matches(query) == 2
    assert matches('"Zoe Chan"') == 4
    assert matches('"Chan Research"') == 0  # Author and venue are separate columns.
    for query in [
        '"folding protein"',
        '"protein methods"',
        '"protein protein"',
        '"protein of folding"',
        '"protein" OR "energy"',
        '"title:protein*"',
        '""',
    ]:
        assert matches(query) == 0


def test_quoted_stopwords_and_repetitions(client, tmp_path):
    papers = [
        make_paper(1, "The rise of the sea"),
        make_paper(2, "The rise of sea levels"),
        make_paper(3, "The rise and rise of sea levels"),
    ]
    (tmp_path / "works.jsonl").write_text("\n".join(map(json.dumps, papers)))
    assert client.get(SEARCH, params={"q": '"of the"'}).json()["items"] == [papers[0]]
    result = client.get(SEARCH, params={"q": '"rise and rise"'}).json()
    assert result["items"] == [papers[2]]


def test_paper_resolves_outgoing_and_incoming_edges(client):
    result = client.get(PAPER, params={"id": "W1"}).json()
    assert result["paper"] == PAPERS[0]
    assert result["references"] == [PAPERS[1]]
    assert result["citedBy"] == [PAPERS[2]]
    assert result["referenceCount"] == result["citedByCount"] == 1
    assert result["related"]
    assert PAPERS[0] not in result["related"]
    assert client.get(PAPER, params={"id": "W9"}).status_code == 404


def test_citations_alone_skip_the_vector_search_and_change_nothing_else(client, monkeypatch):
    complete = client.get(PAPER, params={"id": "W1"}).json()
    assert client.get(PAPER, params={"id": "W1", "related": True}).json() == complete
    monkeypatch.setattr(Scholar, "_nearest", lambda *_: pytest.fail("vectors were searched"))
    citations = client.get(PAPER, params={"id": "W1", "related": False}).json()
    assert complete.pop("related") and citations == complete
    assert client.get(PAPER, params={"id": "W9", "related": False}).status_code == 404
    assert client.get(PAPER, params={"id": "W1", "related": "some"}).status_code == 422


def test_request_bounds(client):
    for params in [
        {"q": "a" * 257},
        {"q": "https://doi.org/10.1000/" + "a" * 233},
        {"q": " ".join(map(str, range(17)))},
        {"q": "  „" + "the " * 17 + "“  "},
        {"q": '"' + "protein " * 17 + '"', "method": "lexical"},
        {"offset": 10001},
        {"offset": -1},
        {"limit": 0},
        {"limit": 51},
        {"sort": "injected"},
        {"method": "unknown"},
        {"field": "a" * 121},
    ]:
        assert client.get(SEARCH, params=params).status_code == 422
    assert client.get(SEARCH, params={"q": "“" + "the " * 16 + "”"}).status_code == 200
    assert client.get(PAPER, params={"id": "x" * 81}).status_code == 422


def test_search_profile_counts_all_filtered_results_not_just_page(client):
    params = {"profile": True, "limit": 1, "since": 2020}
    page = client.get(SEARCH, params=params).json()
    assert len(page["items"]) == 1 and page["total"] == 3
    assert page["profile"] == {
        "fields": {"Biology": 2, "Energy": 1},
        "years": {"2020": 1, "2021": 1, "2022": 1},
        "openAccess": 2,
    }
    empty = client.get(SEARCH, params={**params, "field": "Unknown"}).json()
    assert empty["profile"] == {"fields": {}, "years": {}, "openAccess": 0}
    assert (
        client.get(SEARCH, params={"q": "protein", "method": "semantic"}).status_code
        == 503
    )
    stats = client.get("/api/v1/scholar/stats").json()
    assert stats["size"] == 4 and stats["links"] == 2
    assert stats["semanticAvailable"] is False


def test_binary_retrieval_metrics():
    recall, ndcg = metrics(["C", "A", "B"], {"A", "B"}, 2)
    assert recall == 0.5
    assert ndcg == pytest.approx(1 / (1 + math.log2(3)))


@pytest.mark.parametrize("method", ["lexical", "hybrid"])
def test_quoted_complete_title_precedes_stronger_phrase_hits_and_respects_sort(
    client, tmp_path, method, monkeypatch
):
    from abundance_research import scholar, scholar_index

    # Place every work in the same bucket to ensure the actual title is checked.
    monkeypatch.setattr(scholar_index, "title_bucket", lambda words: 1)
    monkeypatch.setattr(scholar, "title_bucket", lambda words: 1)
    papers = [
        make_paper(1, "Ocean mixing", citations=1, field="Energy"),
        make_paper(2, "Ocean mixing and ocean mixing", citations=1000),
        make_paper(3, "Ocean mixing at high latitudes", citations=9),
        make_paper(4, "Ocean meets mixing", citations=8),
    ]
    papers[0]["keywords"] = [" ".join(["fluid"] * 100)]
    (tmp_path / "works.jsonl").write_text("\n".join(map(json.dumps, papers)))

    def request(**params):
        return client.get(
            SEARCH, params={"method": method, "q": "„OCEAN mixing“", **params}
        ).json()

    result = request(limit=1)
    assert result["total"] == 3
    assert result["items"] == [papers[0]]
    assert request(field="Biology")["items"] == papers[1:3]
    assert request(offset=1)["items"] == papers[1:3]
    assert request(sort="citations")["items"] == [papers[1], papers[2], papers[0]]
    assert request(sort="year")["items"] == [papers[2], papers[1], papers[0]]


def test_a_prepared_catalog_never_builds_and_keeps_its_index(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(cache))
    corpus = tmp_path / "sample.jsonl"
    corpus.write_text("\n".join(map(json.dumps, PAPERS)))
    app = FastAPI()
    app.include_router(scholar_router(ScholarCatalog(tmp_path, prepared_only=True)))
    client = TestClient(app)
    assert client.get(SEARCH).status_code == 503
    assert not cache.exists()

    directory = build(corpus, generation(corpus))
    contents = {path: path.read_bytes() for path in directory.iterdir()}
    assert client.get(SEARCH).json()["total"] == 4
    # A default catalog would index the new file during this request.
    corpus.write_text(json.dumps(PAPERS[1]))
    assert client.get(SEARCH).json()["total"] == 4
    assert {path: path.read_bytes() for path in directory.iterdir()} == contents
    assert list(cache.iterdir()) == [directory]


@pytest.mark.parametrize("damage", ["absent", "cut", "fewer rows"])
@pytest.mark.parametrize("name", ["papers.db", "filters-v2.npz"])
def test_a_partial_title_index_is_not_prepared(tmp_path, monkeypatch, name, damage):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    corpus, fewer = tmp_path / "sample.jsonl", tmp_path / "fewer.jsonl"
    corpus.write_text("\n".join(map(json.dumps, PAPERS)))
    fewer.write_text("\n".join(map(json.dumps, PAPERS[:3])))
    directory = build(corpus, generation(corpus))
    assert find_prepared(directory.name) == directory
    part = directory / name
    if damage == "absent":
        part.unlink()
    elif damage == "cut":
        part.write_bytes(part.read_bytes()[: part.stat().st_size // 2])
    else:
        part.write_bytes((build(fewer, generation(fewer)) / name).read_bytes())
    before = sorted(directory.iterdir())
    with pytest.raises(OSError):
        find_prepared(directory.name)
    assert sorted(directory.iterdir()) == before
