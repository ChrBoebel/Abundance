"""Check the curated evidence sample and its fixed questions offline."""

import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

BACKEND = Path(__file__).resolve().parents[1]
FIELDS = {"id", "title", "url", "year", "authors", "field", "license", "text"}
LINES = (BACKEND / "data/rag-sample.jsonl").read_text("utf-8").splitlines()
DOCUMENTS = [json.loads(line) for line in LINES]
QUESTIONS = json.loads((BACKEND / "evals/rag_questions.json").read_text("utf-8"))
HOSTS = {"doi.org", "arxiv.org"}


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda item: item["id"])
def test_document_matches_the_shared_contract(document):
    assert set(document) == FIELDS
    assert type(document["year"]) is int and 2000 <= document["year"] <= 2026
    assert document["id"].startswith("note-")
    assert document["license"] == "original-note"
    for key in FIELDS - {"year", "authors"}:
        assert isinstance(document[key], str)
        assert document[key] and document[key] == document[key].strip()
    assert document["authors"] and all(
        isinstance(name, str) and name.strip() for name in document["authors"]
    )
    assert 600 <= len(document["text"]) <= 8_000
    url = urlsplit(document["url"])
    assert url.scheme == "https" and url.netloc in HOSTS and len(url.path) > 1


def test_each_study_appears_once():
    assert 10 <= len(DOCUMENTS) <= 16
    for key in ("id", "title", "url", "text"):
        assert len({item[key].casefold() for item in DOCUMENTS}) == len(DOCUMENTS)


def test_questions_cover_every_study_and_include_negative_controls():
    known = {item["id"] for item in DOCUMENTS}
    expected = [set(item["expected"]) for item in QUESTIONS]
    assert all(set(item) == {"question", "expected"} for item in QUESTIONS)
    assert all(item["question"].strip().endswith("?") for item in QUESTIONS)
    assert len({item["question"].casefold() for item in QUESTIONS}) == len(QUESTIONS)
    assert all(
        len(set(item["expected"])) == len(item["expected"]) for item in QUESTIONS
    )
    assert set().union(*expected) == known
    # A question shared by several studies cannot stand in for a dedicated one.
    assert sum(len(ids) == 1 for ids in expected) >= 14
    assert sum(not ids for ids in expected) >= 5
