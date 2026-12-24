"""Damaged texts disappear from both searches without touching stored data."""

import json
import logging
import lzma
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from abundance_research.adapters import local_corpus, passage_vectors, text_exclusions
from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    PassagesAgent,
)
from abundance_research.application.errors import ResearchFailure
from abundance_research.domain import ResearchUnit

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "rag-sample.jsonl"
LONG = " ".join(f"Sleep improves memory in trial {i} of nurses." for i in range(80))
DAMAGED = {
    "W2": f"Sleep \ufffe memory sleep memory. {LONG} Sleep and memory end here.",
    "W5": "Sleep memory \U0001ffff nurses sleep memory.",
}


class Encoder:
    """Place every passage about sleep on one axis, with a small own part."""

    def encode(self, texts, *, query=False):
        rows = np.zeros((len(texts), passage_vectors.DIMENSIONS), np.float32)
        for row, text in zip(rows, texts, strict=True):
            row[0 if "sleep" in text.lower() or "Schlaf" in text else 1] = 1
            row[2 + sha256(text.encode()).digest()[0]] = 0.1
            row /= np.linalg.norm(row)
        return rows


def line(id, text, **changes):
    row = {
        "id": id,
        "title": f"Title of {id}",
        "url": f"https://doi.org/10.1234/{id.lower()}",
        "year": 2020,
        "authors": ["Ada Example"],
        "field": "Medicine",
        "license": "cc-by",
        "text": text,
        **changes,
    }
    return json.dumps(row, ensure_ascii=False) + "\n"


def entry(id, text, **changes):
    digest = sha256(text.encode()).hexdigest()
    return {"id": id, "sha256": digest, "reason": "unicode_noncharacter", **changes}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    monkeypatch.setenv("RAG_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setattr(passage_vectors, "_encoder", Encoder)


@pytest.fixture
def corpus(tmp_path):
    texts = {
        "W1": "Sleep improves memory in one group.",
        **DAMAGED,
        "W3": "Sleep and memory were measured twice.",
        "W4": "Coral reefs lose algae.",
        "W6": "Memory after sleep was better.",
    }
    path = tmp_path / "atlas.jsonl"
    path.write_text("".join(line(id, texts[id]) for id in sorted(texts)), "utf-8")
    return path


ENTRIES = [entry(id, text) for id, text in DAMAGED.items()] + [
    # A work from another frozen corpus is simply not present here.
    entry("W999", "\uffff")
]


@pytest.fixture
def freeze(monkeypatch):
    def activate(*paths, content=None):
        hashes = {sha256(path.read_bytes()).hexdigest(): 2 for path in paths}
        content = json.dumps(ENTRIES).encode() if content is None else content
        monkeypatch.setattr(text_exclusions, "CORPORA", hashes)
        monkeypatch.setattr(text_exclusions, "_read_resource", lambda: content)

    return activate


def ids(hits):
    return [hit.document_id for hit in hits]


def test_damaged_texts_take_no_place_in_lexical_search(corpus, freeze):
    before = LocalCorpusEvidenceSource(corpus)
    assert "W2" in ids(before.retrieve("sleep memory", limit=3))
    freeze(corpus)
    source = LocalCorpusEvidenceSource(corpus)
    hits = source.retrieve("sleep memory", limit=3)
    assert sorted(ids(hits)) == ["W1", "W3", "W6"]
    # Other works keep their passage IDs, scores and order.
    everything = before.retrieve("sleep memory", limit=9)
    assert hits == [hit for hit in everything if hit.document_id not in DAMAGED]
    rows = "SELECT passage, doc, text FROM passages ORDER BY passage"
    assert source._index().execute(rows).fetchall() == before._index().execute(rows).fetchall()


def test_damaged_texts_take_no_place_in_vector_search(corpus, freeze):
    assert passage_vectors.main([str(corpus)]) == 0
    before = LocalCorpusEvidenceSource(corpus)
    before.vector_version()
    freeze(corpus)
    source = LocalCorpusEvidenceSource(corpus)
    assert before.vector_version() == source.vector_version() == passage_vectors.VERSION
    # W2 alone has several passages, so it could fill every place.
    assert len(source._excluded) > 3
    full = before._vectors.search("Schlaf", limit=99)
    assert {row for row, _ in full} >= source._excluded
    expected = [item for item in full if item[0] not in source._excluded]
    assert source._vectors.search("Schlaf", limit=3) == expected[:3] and len(expected) == 3
    # No word matches, so only the vectors can find these works.
    assert sorted(ids(source.retrieve("Schlaf", limit=3))) == ["W1", "W3", "W6"]


@pytest.mark.asyncio
async def test_agent_returns_no_lead_from_a_damaged_text(corpus, freeze):
    freeze(corpus)
    agent = PassagesAgent([LocalCorpusEvidenceSource(corpus)])
    result = await agent.search(
        ResearchUnit(question="sleep memory", purpose="test"), max_results=5
    )
    assert sorted(lead.title for lead in result.leads) == [f"Title of W{i}" for i in (1, 3, 6)]
    assert "local-corpus-text-exclusions" in [a.name for a in agent.observability_artifacts("")]


def test_manifest_names_corpus_and_list_without_changing_the_corpus(corpus, freeze):
    plain = LocalCorpusEvidenceSource(corpus)
    assert plain.exclusion_version() is None
    freeze(corpus)
    source = LocalCorpusEvidenceSource(corpus)
    # Nothing is claimed before the list has been applied.
    assert source.observability_artifacts("") == plain.observability_artifacts("")[:1]
    version = source.exclusion_version()
    *others, filtered = source.observability_artifacts("")
    assert tuple(others) == plain.observability_artifacts("")
    assert (filtered.name, filtered.version) == ("local-corpus-text-exclusions", version)
    freeze(corpus, content=json.dumps(ENTRIES[:2]).encode())
    assert LocalCorpusEvidenceSource(corpus).exclusion_version() not in {None, version}
    with corpus.open("a", encoding="utf-8") as stream:
        stream.write(line("W7", "Sleep and memory again."))
    freeze(corpus)
    assert LocalCorpusEvidenceSource(corpus).exclusion_version() not in {None, version}


def test_other_corpora_and_the_sample_never_read_the_list(corpus, freeze, monkeypatch):
    freeze(corpus)
    monkeypatch.setattr(text_exclusions, "_read_resource", lambda: pytest.fail("list was read"))
    sample = LocalCorpusEvidenceSource(SAMPLE)
    assert sample.retrieve("Homeoffice") and sample._excluded == frozenset()
    assert len(sample.observability_artifacts("")) == 2


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"[]",
        b"{}",
        b"\xff",
        json.dumps([{**ENTRIES[0], "text": "x"}]).encode(),
        json.dumps([{**ENTRIES[0], "reason": "other"}]).encode(),
        json.dumps([{**ENTRIES[0], "sha256": "A" * 64}]).encode(),
        json.dumps([{**ENTRIES[0], "id": 2}]).encode(),
        json.dumps([ENTRIES[0], ENTRIES[0]]).encode(),
    ],
)
def test_invalid_list_stops_only_the_frozen_corpus_before_any_build(
    corpus, freeze, monkeypatch, content
):
    freeze(corpus, content=content)
    assert LocalCorpusEvidenceSource(SAMPLE).retrieve("Homeoffice")
    monkeypatch.setattr(LocalCorpusEvidenceSource, "_build", lambda _: pytest.fail("built"))
    with pytest.raises(ResearchFailure):
        LocalCorpusEvidenceSource(corpus).retrieve("sleep memory")


def test_missing_or_damaged_resource_is_an_error(corpus, freeze, monkeypatch):
    freeze(corpus)
    for error in (FileNotFoundError(), lzma.LZMAError(), EOFError()):

        def fail(error=error):
            raise error

        monkeypatch.setattr(text_exclusions, "_read_resource", fail)
        with pytest.raises(ResearchFailure):
            LocalCorpusEvidenceSource(corpus).retrieve("sleep memory")


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        (entry("W2", DAMAGED["W2"] + "."), "different text"),
        (entry("W3", "Sleep and memory were measured twice."), "intact text"),
    ],
)
def test_entry_for_another_text_is_detected_and_not_applied(
    corpus, freeze, caplog, changed, message
):
    freeze(corpus, content=json.dumps([ENTRIES[1], changed]).encode())
    source = LocalCorpusEvidenceSource(corpus)
    with caplog.at_level(logging.ERROR), pytest.raises(ResearchFailure):
        source.retrieve("sleep memory")
    assert message in caplog.text
    assert "W2" not in caplog.text and "W3" not in caplog.text and "Sleep" not in caplog.text
    assert source._db is None and source._exclusions is None


def test_missing_entry_is_noticed(corpus, freeze):
    freeze(corpus, content=json.dumps(ENTRIES[1:]).encode())
    with pytest.raises(ResearchFailure):
        LocalCorpusEvidenceSource(corpus).retrieve("sleep memory")


def test_warm_start_neither_rebuilds_nor_scans_passages(corpus, freeze, monkeypatch):
    LocalCorpusEvidenceSource(corpus).retrieve("sleep memory")
    stored = {path: path.stat().st_mtime_ns for path in (corpus.parent / "index").iterdir()}
    freeze(corpus)
    monkeypatch.setattr(LocalCorpusEvidenceSource, "_fill", lambda *_: pytest.fail("rebuilt"))
    source = LocalCorpusEvidenceSource(corpus)
    corpus.unlink()  # The text is confirmed from the index alone.
    statements = []
    find = LocalCorpusEvidenceSource._find_excluded

    def traced(self, db, exclusions):
        db.set_trace_callback(statements.append)
        try:
            return find(self, db, exclusions)
        finally:
            db.set_trace_callback(None)

    monkeypatch.setattr(LocalCorpusEvidenceSource, "_find_excluded", traced)
    assert sorted(ids(source.retrieve("sleep memory"))) == ["W1", "W3", "W6"]
    source.retrieve("sleep memory")
    # One lookup by ID, then a binary search and one read per damaged text.
    assert sum("documents" in text for text in statements) == 1
    assert all("documents" in text or "passage=" in text or "passage>=" in text for text in statements)
    assert len(statements) <= 1 + 2 * (source._passage_count.bit_length() + 2)
    assert {p: p.stat().st_mtime_ns for p in (corpus.parent / "index").iterdir()} == stored


def test_vectors_can_still_be_reused_for_a_longer_corpus(corpus, freeze, monkeypatch, capsys):
    monkeypatch.setattr(passage_vectors, "_CHUNK", 2)
    assert passage_vectors.main([str(corpus)]) == 0
    first = Path(capsys.readouterr().out.strip())
    content = first.read_bytes()
    longer = corpus.with_name("atlas-en-de.jsonl")
    longer.write_bytes(corpus.read_bytes() + line("W8", "Schlaf hilft.").encode())
    freeze(corpus, longer)
    # The same file is still found, and all passages keep a vector.
    assert passage_vectors.main([str(corpus)]) == 0
    assert Path(capsys.readouterr().out.strip()) == first
    assert passage_vectors.main([str(longer), "--reuse-prefix", str(corpus)]) == 0
    second = Path(capsys.readouterr().out.strip())
    assert first.read_bytes() == content
    copied = len(content) // (2 * 385 * 4) * (2 * 385 * 4)
    assert second.read_bytes()[:copied] == content[:copied]
    source = LocalCorpusEvidenceSource(longer)
    assert sorted(ids(source.retrieve("Schlaf", limit=9))) == ["W1", "W3", "W6", "W8"]


def test_text_is_rebuilt_exactly_from_overlapping_passages():
    text = DAMAGED["W2"]
    spans = local_corpus.split_passages(text)
    assert len(spans) > 2 and any(b[0] < a[1] for a, b in zip(spans, spans[1:]))


def test_bundled_list_is_valid_for_every_frozen_corpus():
    assert sha256(SAMPLE.read_bytes()).hexdigest() not in text_exclusions.CORPORA
    loaded = [text_exclusions.load_exclusions(corpus) for corpus in text_exclusions.CORPORA]
    assert [item.expected for item in loaded] == [1, 6, 6, 6]
    assert {len(item.digests) for item in loaded} == {6}
    assert len({item.version for item in loaded}) == 4
    pattern = text_exclusions._NONCHARACTER
    assert all(pattern.search(char) for char in "\ufdd0\ufdef\ufffe\uffff\U0010ffff")
    assert not any(pattern.search(char) for char in "\ufdcf\ufdf0\ufffd\U0001fffd aä")
