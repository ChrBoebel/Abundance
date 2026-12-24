"""Check the recorded answer export without a model or network."""

import json

from evals import recorded_answers as export
from tests.test_rag_demo import FIRST, PASSAGE, claim, hit, output


def test_export_contains_only_accepted_claims_and_their_exact_passages():
    hits = {"yes": [hit()], "no": [hit()], "none": []}

    def call(body):
        payload = json.loads(body["messages"][1]["content"])
        if payload["question"] == "no":
            return '{"answerable": false}'
        return output(claim(), claim(text="Es waren 99 Prozent."))

    report = export.record(list(hits), hits.__getitem__, call)
    yes, no, none = report["cases"]
    (passage,) = yes["passages"]
    assert yes["sentences"] == [
        {"text": claim()["sentence"], "passages": [passage["id"]]}
    ]
    assert passage["text"] == FIRST == PASSAGE[0:46]
    assert passage["label"] == "Studiennotiz · note-a · Zeichen 100–146"
    assert yes["note"].startswith("1 von 2 Aussagen verworfen")
    assert "99" not in json.dumps(report["cases"])
    assert no["sentences"] == no["passages"] == none["passages"] == []
    assert "nicht beantwortbar" in no["note"] and "nicht aufgerufen" in none["note"]


def test_failed_model_call_writes_no_partial_export(monkeypatch, capsys):
    def fail(*_):
        raise export.GenerationError("Test")

    monkeypatch.setattr(export, "record", fail)
    assert export.main() == 1
    assert capsys.readouterr().out == ""


def test_published_recording_resolves_every_citation_to_the_exact_note():
    """Catch changed offsets, source mismatches and orphaned passages offline."""
    from datetime import date

    fixture = export.CORPUS.parents[2] / "frontend/lib/recorded-answers.json"
    recording = json.loads(fixture.read_text("utf-8"))
    date.fromisoformat(recording["recordedAt"])
    assert recording["model"] == export.MODEL_LABEL
    assert recording["corpus"] == export.CORPUS_LABEL
    questions = json.loads(export.QUESTIONS.read_text("utf-8"))
    documents = {
        row["id"]: row
        for row in map(json.loads, export.CORPUS.read_text("utf-8").splitlines())
    }
    assert [case["question"] for case in recording["cases"]] == [
        questions[index]["question"] for index in export.SELECTED
    ]
    for index, case in zip(export.SELECTED, recording["cases"], strict=True):
        expected = questions[index]["expected"]
        citations = {p for sentence in case["sentences"] for p in sentence["passages"]}
        assert citations == {p["id"] for p in case["passages"]}
        assert len(citations) == len(case["passages"])
        assert all(s["text"].strip() and s["passages"] for s in case["sentences"])
        if not case["sentences"]:
            assert not expected and case["note"].strip()
        for passage in case["passages"]:
            doc_id, bounds = passage["id"].split(":")
            assert doc_id in expected
            doc = documents[doc_id]
            start, end = map(int, bounds.split("-"))
            assert 0 <= start < end <= len(doc["text"])
            assert passage["text"] == doc["text"][start:end]
            assert (
                passage["label"] == f"Studiennotiz · {doc_id} · Zeichen {start}–{end}"
            )
            assert passage["url"] == doc["url"] and passage["title"] == doc["title"]
