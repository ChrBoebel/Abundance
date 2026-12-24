"""Both local retrieval agents, and the rule for which text may leave the machine."""

import asyncio
import json
import logging
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from abundance_research import scholar
from abundance_research.adapters import local_corpus
from abundance_research.adapters.catalog import CatalogAgent
from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    PassagesAgent,
)
from abundance_research.application.contracts import RetrievalAgent
from abundance_research.application.errors import ResearchFailure
from abundance_research.domain import EvidenceRelation, Origin, ResearchUnit
from abundance_research.observability import ModelUsage
from abundance_research.scholar import ScholarCatalog, scholar_router

CANARY = "zebrafalter-7731"
LOCKED = f"Sleep improves memory in nurses. {CANARY} is the locked detail."


@pytest.fixture(autouse=True)
def private_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "scholar"))
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))


def paper(id: str, title: str, **changes) -> dict:
    return {
        "id": id,
        "title": title,
        "year": 2020,
        "doi": f"10.1000/{id.lower()}",
        "authors": ["Ada Example"],
        "url": f"https://doi.org/10.1000/{id.lower()}",
        "venue": "Research",
        "source": "OpenAlex",
        "field": "Medicine",
        "openAccess": True,
        "citations": 1,
        "references": [],
        "keywords": ["Health"],
        **changes,
    }


def document(id: str, text: str, license: str = "original-note", **changes) -> dict:
    return {
        "id": id,
        "title": f"Title of {id}",
        "url": f"https://doi.org/10.1000/{id.lower()}",
        "year": 2020,
        "authors": ["Ada Example"],
        "field": "Medicine",
        "license": license,
        "text": text,
        **changes,
    }


def write(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def unit(question: str = "sleep memory nurses", **changes) -> ResearchUnit:
    return ResearchUnit(question=question, purpose="test", **changes)


def agent_for(tmp_path: Path, *rows: dict) -> CatalogAgent:
    write(tmp_path / "sample.jsonl", list(rows))
    return CatalogAgent(ScholarCatalog(tmp_path))


@pytest.mark.parametrize(("sign", "code"), [("#", "%23"), ("?", "%3F"), ("%23", "%2523")])
def test_the_link_of_a_lead_names_its_whole_doi(sign, code):
    lead = local_corpus.bibliographic_lead(
        ResearchUnit(question="fog", purpose="test"), Origin.CATALOG, document_id="W1",
        title="Fog", authors=[], year=2024, url="https://openalex.org/W1", doi=f"10.1234/a{sign}b",
    )
    assert lead and lead.doi == f"10.1234/a{sign}b" and lead.key == f"doi:{lead.doi}"
    assert lead.urls == [f"https://doi.org/10.1234/a{code}b"]


@pytest.mark.asyncio
async def test_catalog_returns_bibliographic_leads_and_no_text(tmp_path):
    agent = agent_for(
        tmp_path,
        paper("W1", "Sleep and memory in nurses"),
        paper("W2", "Sleep apnea devices"),
        paper("W3", "Sleep memory of nurses", doi="10.48550/arXiv.2401.00001", url="https://openalex.org/W3"),
        paper("W4", "Memory and sleep, nurses at night", doi="", url="https://openalex.org/W4"),
        paper("W5", "Coral reefs"),
        paper("W6", "A randomized trial of donanemab"),
    )
    planned = unit(intent="Hilft Schlaf dem Gedächtnis von Pflegekräften?")
    protocol: RetrievalAgent = agent
    result = await protocol.search(planned, max_results=5)

    assert (agent.name, agent.origin, result.evidence) == ("catalog", Origin.CATALOG, [])
    leads = {lead.key: lead for lead in result.leads}
    # One shared word is not enough to open a page.
    assert set(leads) == {"doi:10.1000/w1", "arxiv:2401.00001", "openalex:W4"}
    first = leads["doi:10.1000/w1"]
    assert first.urls == ["https://doi.org/10.1000/w1"]
    assert (first.authors, first.year, first.origins) == (["Ada Example"], 2020, [Origin.CATALOG])
    assert (first.unit_id, first.question) == (planned.id, planned.intent)
    assert leads["arxiv:2401.00001"].urls[0] == "https://arxiv.org/abs/2401.00001"
    # A catalog page is not the original.
    assert "openalex.org" not in result.model_dump_json()
    assert leads["openalex:W4"].urls == [] and leads["openalex:W4"].doi is None

    assert len((await agent.search(planned, max_results=1)).leads) == 1
    # Words about the study design alone do not make a match.
    for question in ("remote work turnover randomized trial", "medieval tax policy", "the and of", '"* OR ((('):
        assert (await agent.search(unit(question), max_results=5)).leads == []
    exact = await agent.search(unit("https://doi.org/10.1000/W5"), max_results=5)
    assert [lead.key for lead in exact.leads] == ["doi:10.1000/w5"]


@pytest.mark.asyncio
async def test_catalog_agent_and_public_routes_share_one_index(tmp_path, monkeypatch):
    write(tmp_path / "sample.jsonl", [paper("W1", "Sleep and memory in nurses")])
    opened = []

    class Counted(scholar.Scholar):
        def __init__(self, directory):
            opened.append(directory)
            super().__init__(directory)

    monkeypatch.setattr(scholar, "Scholar", Counted)
    catalog = ScholarCatalog(tmp_path)
    agent = CatalogAgent(catalog)
    app = FastAPI()
    app.include_router(scholar_router(catalog))
    assert opened == [] and agent.observability_artifacts("") == ()

    results = await asyncio.gather(*(agent.search(unit(), max_results=3) for _ in range(4)))
    page = await asyncio.to_thread(TestClient(app).get, "/api/v1/scholar/search", params={"q": "sleep"})
    assert all(len(result.leads) == 1 for result in results) and page.json()["total"] == 1
    assert len(opened) == 1
    assert agent.observability_artifacts("")[0].version == catalog.version


@pytest.mark.asyncio
async def test_missing_or_damaged_catalog_disables_only_its_agent(tmp_path, caplog):
    notes = write(tmp_path / "notes.jsonl", [document("N1", "Sleep improves memory in nurses.")])
    passages = PassagesAgent([LocalCorpusEvidenceSource(notes)])
    missing = CatalogAgent(ScholarCatalog(tmp_path / "missing"))
    (tmp_path / "sample.jsonl").write_text(f'{{"id": "{CANARY}"')
    for agent in (missing, CatalogAgent(ScholarCatalog(tmp_path))):
        with caplog.at_level(logging.WARNING), pytest.raises(ResearchFailure) as caught:
            await agent.search(unit(), max_results=3)
        assert "Katalog" in caught.value.public_message
        assert caught.value.__suppress_context__
        assert CANARY not in str(caught.value) + caplog.text
        assert str(tmp_path) not in str(caught.value) + caplog.text
    assert len((await passages.search(unit(), max_results=3)).evidence) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("license", ["cc-by", "unknown", "Original-Note", "original-note "])
async def test_unreleased_text_never_leaves_the_agent(tmp_path, caplog, license):
    path = write(
        tmp_path / "atlas.jsonl",
        [document("note-1", LOCKED, license), document("N2", "Sleep helps memory in nurses.")],
    )
    source = LocalCorpusEvidenceSource(path)
    agent = PassagesAgent([source])
    with caplog.at_level(logging.DEBUG):
        result = await agent.search(unit(), max_results=5)
        # The canary itself finds the document and still stays inside.
        named = await agent.search(unit(f"locked detail {CANARY}", intent="locked detail"), max_results=5)
        legacy = await source.search(unit(), max_results=5)

    assert [record.metadata["document_id"] for record in result.evidence] == ["N2"]
    (lead,) = result.leads
    assert (lead.key, lead.authors, lead.origins) == ("doi:10.1000/note-1", ["Ada Example"], [Origin.PASSAGES])
    assert len(named.leads) == 1 and named.evidence == [] and named.leads[0].question == "locked detail"
    assert [record.metadata["document_id"] for record in legacy] == ["N2"]
    outside = [result.model_dump_json(), named.model_dump_json(), caplog.text]
    outside += [record.model_dump_json() for record in legacy]
    assert not any(CANARY in text or "is the locked" in text for text in outside)

    hit = next(hit for hit in source.retrieve("sleep memory nurses") if hit.license == license)
    with pytest.raises(ValueError) as caught:
        source._record(hit, unit())
    assert CANARY not in str(caught.value)


@pytest.mark.asyncio
async def test_errors_of_a_corpus_never_carry_its_text(tmp_path, monkeypatch, caplog):
    path = write(tmp_path / "atlas.jsonl", [document("A1", LOCKED, "cc-by")])

    def leak(*_):
        raise RuntimeError(LOCKED)

    monkeypatch.setattr(LocalCorpusEvidenceSource, "_hits", leak)
    with caplog.at_level(logging.DEBUG), pytest.raises(ResearchFailure) as caught:
        await PassagesAgent([LocalCorpusEvidenceSource(path)]).search(unit(), max_results=3)
    failure = caught.value
    assert CANARY not in caplog.text + str(failure) + failure.public_message
    assert failure.__cause__ is None and failure.__context__ is None


@pytest.mark.asyncio
async def test_notes_and_atlas_are_alternated_and_a_note_wins_over_its_own_lead(tmp_path):
    notes = write(
        tmp_path / "notes.jsonl",
        [document("N1", "Sleep improves memory in nurses."), document("N2", "Memory of nurses needs sleep.")],
    )
    atlas = write(
        tmp_path / "atlas.jsonl",
        [
            document("W1", LOCKED, "cc-by", url="https://doi.org/10.1000/N1"),
            document("W2", LOCKED, "cc-by"),
            document("W3", LOCKED, "cc-by"),
        ],
    )
    opened = []

    def open_atlas() -> LocalCorpusEvidenceSource:
        opened.append(1)
        return LocalCorpusEvidenceSource(atlas)

    # The order of the corpora does not decide which text is released.
    for sources in ([LocalCorpusEvidenceSource(notes), open_atlas], [open_atlas, LocalCorpusEvidenceSource(notes)]):
        opened.clear()
        agent = PassagesAgent(sources)
        assert opened == []
        challenge = unit(relation=EvidenceRelation.CHALLENGES)
        everything = await agent.search(challenge, max_results=9)
        assert {record.work_key for record in everything.evidence} == {"doi:10.1000/n1", "doi:10.1000/n2"}
        assert {lead.key for lead in everything.leads} == {"doi:10.1000/w2", "doi:10.1000/w3"}
        assert everything.evidence[0].origins == [Origin.PASSAGES]
        assert everything.evidence[0].relation is EvidenceRelation.CHALLENGES
        limited = await agent.search(challenge, max_results=2)
        assert len(limited.evidence) + len(limited.leads) == 2
        assert opened == [1]
        names = [item.name for item in agent.observability_artifacts("")]
        assert len(names) == len(set(names)) and "local-corpus" in names


@pytest.mark.asyncio
async def test_one_missing_corpus_leaves_the_other_searchable(tmp_path):
    notes = write(tmp_path / "notes.jsonl", [document("N1", "Sleep improves memory in nurses.")])

    def missing() -> LocalCorpusEvidenceSource:
        return LocalCorpusEvidenceSource(tmp_path / "missing.jsonl")

    agent = PassagesAgent([missing, LocalCorpusEvidenceSource(notes)])
    assert len((await agent.search(unit(), max_results=3)).evidence) == 1
    with pytest.raises(ResearchFailure) as caught:
        await PassagesAgent([missing]).search(unit(), max_results=3)
    assert str(tmp_path) not in str(caught.value)


@pytest.mark.asyncio
async def test_facet_in_the_inquiry_language_finds_what_the_english_query_misses(tmp_path):
    notes = write(
        tmp_path / "notes.jsonl", [document("N1", "Schlaf verbessert das Gedächtnis von Pflegekräften.")]
    )
    agent = PassagesAgent([LocalCorpusEvidenceSource(notes)])
    assert (await agent.search(unit(), max_results=3)).evidence == []
    planned = unit(intent="Verbessert Schlaf das Gedächtnis?")
    (record,) = (await agent.search(planned, max_results=3)).evidence
    assert record.research_unit_id == planned.id


class PaidEncoder:
    """Count one paid request for every question that is not cached."""

    def __init__(self) -> None:
        self.questions: list[str] = []
        self.usage = ModelUsage()

    def ask(self, question: str) -> None:
        self.questions.append(question)
        self.usage = self.usage.add(ModelUsage(model_calls=1, priced_calls=1, cost_usd=0.001))

    def take_usage(self) -> ModelUsage:
        usage, self.usage = self.usage, ModelUsage()
        return usage


@pytest.mark.asyncio
async def test_query_and_facet_are_paid_once_and_booked_on_their_unit(tmp_path, monkeypatch):
    notes = write(tmp_path / "notes.jsonl", [document("N1", "Sleep improves memory in nurses.")])
    atlas = write(tmp_path / "atlas.jsonl", [document("W1", LOCKED, "cc-by")])
    encoder = PaidEncoder()
    source = LocalCorpusEvidenceSource(notes)
    source.retrieve("open the index")
    source._embeddings = encoder
    ranked = source._ranked
    monkeypatch.setattr(source, "_ranked", lambda db, q: (encoder.ask(q), ranked(db, q))[1])
    agent = PassagesAgent([source, LocalCorpusEvidenceSource(atlas)])

    both = unit(id="u1", intent="Hilft Schlaf?")
    same = unit(id="u2", intent="sleep memory nurses")
    await asyncio.gather(agent.search(both, max_results=3), agent.search(same, max_results=3))
    assert sorted(encoder.questions) == ["Hilft Schlaf?", "sleep memory nurses", "sleep memory nurses"]
    first, second = agent.drain_usage("u1"), agent.drain_usage("u2")
    assert (first.model_calls, second.model_calls) == (2, 1)
    assert first.cost_usd == pytest.approx(0.002)
    assert agent.drain_usage("u1").model_calls == 0


@pytest.mark.asyncio
async def test_cancelled_search_pays_for_no_further_question(tmp_path, monkeypatch):
    notes = write(tmp_path / "notes.jsonl", [document("N1", "Sleep improves memory in nurses.")])
    source = LocalCorpusEvidenceSource(notes)
    started, release, finished, asked = threading.Event(), threading.Event(), threading.Event(), []
    retrieve = source._retrieve

    def slow(db, question, limit):
        asked.append(question)
        started.set()
        assert release.wait(5)
        return retrieve(db, question, limit)

    monkeypatch.setattr(source, "_retrieve", slow)
    collect = PassagesAgent._collect

    def tracked(*arguments):
        try:
            return collect(*arguments)
        finally:
            finished.set()

    monkeypatch.setattr(local_corpus.PassagesAgent, "_collect", tracked)
    task = asyncio.create_task(PassagesAgent([source]).search(unit(intent="Hilft Schlaf?"), max_results=3))
    try:
        await asyncio.to_thread(started.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
    assert await asyncio.to_thread(finished.wait, 5)
    assert asked == ["sleep memory nurses"]
