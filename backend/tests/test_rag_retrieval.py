"""Check the title diagnostic with a synthetic corpus and a fake encoder."""

import json
from hashlib import sha256

import numpy as np
import pytest

from abundance_research.adapters import passage_vectors, text_exclusions
from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from evals import rag_retrieval as diagnostic


def document(name, title, text, field="Physics"):
    return {
        "id": name,
        "title": title,
        "url": f"https://doi.org/10.1/{name}",
        "year": 2024,
        "authors": ["Synthetic Author"],
        "field": field,
        "license": "cc-by",
        "text": text,
    }


DOCUMENTS = [
    document("W1", "Copper lattice", "The copper lattice bends under load."),
    # Only the fake encoder connects this title with its abstract.
    document("W2", "Glowing gas", "Plasma emits visible light."),
    # This title matches the abstract of another work.
    document("W3", "Paper bridge", "Cellulose spans were folded.", "Arts"),
    document("W4", "Unrelated heading", "A paper bridge carried weights.", "Arts"),
]


class FakeEncoder:
    """Give the gas title and the plasma abstract the same direction."""

    def encode(self, texts, *, query=False):
        rows = np.zeros((len(texts), passage_vectors.DIMENSIONS), np.float32)
        for row, text in zip(rows, texts):
            if "gas" in text or "Plasma" in text:
                row[0] = 1
            else:
                row[1 if query else 2] = 1
        return rows


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    monkeypatch.setattr(passage_vectors, "_encoder", FakeEncoder)
    path = tmp_path / "private-corpus.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in DOCUMENTS), "utf-8")
    return path


@pytest.fixture
def vectors(corpus):
    source = LocalCorpusEvidenceSource(corpus)
    version = source.observability_artifacts("")[0].version
    return passage_vectors.build_vectors(
        source._index(), version, encoder=FakeEncoder()
    )


def test_selection_uses_the_smallest_id_hashes_and_only_titles():
    rows = [document(f"W{i}", f"title {i}", "SECRET ABSTRACT") for i in range(30)]
    rows.append(document("X1", "small field", "SECRET ABSTRACT", "Arts"))
    cases = diagnostic.select(rows)
    assert cases == diagnostic.select(reversed(rows))
    assert cases[0] == ("Arts", "X1", "small field")
    expected = sorted(
        (f"W{i}" for i in range(30)), key=lambda i: sha256(i.encode()).hexdigest()
    )
    assert [case[1] for case in cases[1:]] == expected[: diagnostic.PER_FIELD]
    assert "SECRET" not in str(cases)


def test_comparison_separates_other_results_from_empty_ones(corpus, vectors):
    report = diagnostic.compare(LocalCorpusEvidenceSource(corpus))
    assert report["overall"] == {
        "queries": 4,
        "lexical": {"hit@1": 1, "hit@5": 1, "other_only": 1, "empty": 2},
        "combined": {"hit@1": 2, "hit@5": 2, "other_only": 1, "empty": 1},
    }
    assert report["fields"]["Arts"]["combined"] == {
        "hit@1": 0,
        "hit@5": 0,
        "other_only": 1,
        "empty": 1,
    }
    assert report["versions"]["local-corpus-vectors"] == passage_vectors.VERSION


def exclude(monkeypatch, path, *rows):
    """Freeze a corpus file together with a list of its damaged texts."""
    entries = [
        {
            "id": row["id"],
            "sha256": sha256(row["text"].encode()).hexdigest(),
            "reason": text_exclusions.REASON,
        }
        for row in rows
    ]
    # A work of another corpus is on the same list and must not count.
    other = {"id": "W999", "sha256": "0" * 64, "reason": text_exclusions.REASON}
    content = json.dumps([*entries, other]).encode()
    digest = sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(text_exclusions, "CORPORA", {digest: len(rows)})
    monkeypatch.setattr(text_exclusions, "_read_resource", lambda: content)


def test_excluded_targets_are_counted_and_stay_among_the_queries(
    corpus, monkeypatch, capsys
):
    damaged = DOCUMENTS[0] | {"text": "The copper lattice bends \ufffe under load."}
    rows = [damaged, *DOCUMENTS[1:]]
    corpus.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
    source = LocalCorpusEvidenceSource(corpus)
    version = source.observability_artifacts("")[0].version
    passage_vectors.build_vectors(source._index(), version, encoder=FakeEncoder())
    before = diagnostic.compare(LocalCorpusEvidenceSource(corpus))
    assert "excluded_targets" not in json.dumps(before)

    exclude(monkeypatch, corpus, damaged)
    assert diagnostic.main([str(corpus)]) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["overall"] == {
        "queries": 4,
        "excluded_targets": 1,
        "lexical": {"hit@1": 0, "hit@5": 0, "other_only": 1, "empty": 3},
        "combined": {"hit@1": 1, "hit@5": 1, "other_only": 1, "empty": 2},
    }
    fields = report["fields"]
    assert {name: part["excluded_targets"] for name, part in fields.items()} == {
        "Arts": 0,
        "Physics": 1,
    }
    assert fields["Physics"]["queries"] == before["fields"]["Physics"]["queries"] == 2
    assert fields["Arts"] == before["fields"]["Arts"] | {"excluded_targets": 0}
    added = report["versions"].keys() - before["versions"].keys()
    assert added == {"local-corpus-text-exclusions"}
    assert not [row["id"] for row in rows if row["id"] in output]


def test_output_is_stable_and_contains_no_corpus_content(corpus, vectors, capsys):
    outputs = []
    for _ in range(2):
        assert diagnostic.main([str(corpus)]) == 0
        outputs.append(capsys.readouterr().out)
    assert outputs[0] == outputs[1]
    private = [str(corpus), corpus.name]
    private += [row[key] for row in DOCUMENTS for key in ("id", "title", "text", "url")]
    assert not [value for value in private if value in outputs[0]]


def test_missing_vectors_fail_without_a_report(corpus, capsys):
    assert diagnostic.main([str(corpus)]) == 1
    output = capsys.readouterr()
    assert output.out == "" and "No usable passage vectors" in output.err
    assert str(corpus) not in output.err


def test_encoding_failure_never_passes_as_a_combined_result(
    corpus, vectors, monkeypatch
):
    monkeypatch.setattr(passage_vectors.PassageVectors, "search", lambda *_, **__: None)
    with pytest.raises(diagnostic.MissingVectorsError, match="Encoding failed"):
        diagnostic.compare(LocalCorpusEvidenceSource(corpus))


@pytest.fixture
def questions():
    return [
        {"field": "Physics", "id": "W2", "question": "Warum leuchtet gas?"},
        {"field": "Arts", "id": "W3", "question": "Was passiert mit cellulose spans?"},
    ]


def write(path, value):
    path.write_text(json.dumps(value), "utf-8")
    return path


def test_questions_replace_titles_and_bind_the_file(
    corpus, vectors, questions, tmp_path, capsys
):
    path = write(tmp_path / "questions.json", questions)
    seen = []

    class Recorder(LocalCorpusEvidenceSource):
        def retrieve(self, question, *, limit=5):
            seen.append(question)
            return super().retrieve(question, limit=limit)

    report = diagnostic.compare(Recorder(corpus), path)
    assert sorted(seen) == sorted(row["question"] for row in questions * 2)
    assert report["protocol"] == diagnostic.QUESTION_PROTOCOL
    assert report["per_field"] == 1 and report["overall"]["queries"] == 2
    assert report["overall"]["lexical"]["hit@1"] == 1
    assert report["overall"]["combined"]["hit@1"] == 2
    assert report["versions"]["questions"] == sha256(path.read_bytes()).hexdigest()
    assert diagnostic.main([str(corpus), "--questions", str(path)]) == 0
    output = capsys.readouterr().out
    assert json.loads(output) == report
    assert not [
        row for row in questions if row["id"] in output or row["question"] in output
    ]


def test_titles_remain_the_default(corpus, vectors):
    report = diagnostic.compare(LocalCorpusEvidenceSource(corpus))
    assert report["protocol"] == "title-to-abstract-v1" and report["per_field"] == 10
    assert set(report["versions"]) == {"local-corpus", "local-corpus-vectors"}


@pytest.mark.parametrize(
    "change",
    [
        lambda rows: rows[:1],
        lambda rows: [*rows, rows[0]],
        lambda rows: [{**rows[0], "id": "W1"}, rows[1]],
        lambda rows: [{**rows[0], "field": "Arts"}, rows[1]],
        lambda rows: [{**rows[0], "question": "  "}, rows[1]],
        lambda rows: [{**rows[0], "question": None}, rows[1]],
        lambda rows: [{**rows[0], "note": "extra"}, rows[1]],
        lambda rows: {"questions": rows},
        lambda rows: [],
    ],
    ids=[
        "missing",
        "repeated",
        "id",
        "field",
        "blank",
        "type",
        "key",
        "object",
        "empty",
    ],
)
def test_unsuitable_questions_stop_before_any_search(
    corpus, vectors, questions, tmp_path, monkeypatch, capsys, change
):
    path = write(tmp_path / "questions.json", change(questions))
    monkeypatch.setattr(
        LocalCorpusEvidenceSource, "retrieve", lambda *_, **__: pytest.fail("searched")
    )
    assert diagnostic.main([str(corpus), "--questions", str(path)]) == 1
    output = capsys.readouterr()
    assert output.out == "" and "uestion" in output.err
    assert "W1" not in output.err and str(path) not in output.err


def test_unreadable_question_file_is_reported(corpus, vectors, tmp_path):
    path = tmp_path / "questions.json"
    for prepare in (lambda: None, lambda: path.write_text("{", "utf-8")):
        prepare()
        with pytest.raises(diagnostic.QuestionFileError, match="not valid JSON"):
            diagnostic.compare(LocalCorpusEvidenceSource(corpus), path)


@pytest.fixture
def transfer(corpus, questions, tmp_path):
    """Search a changed corpus with questions fixed on the original one."""
    path = write(tmp_path / "questions.json", questions)

    def run(rows, reference=corpus):
        target = tmp_path / "private-target.jsonl"
        target.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
        source = LocalCorpusEvidenceSource(target)
        version = source.observability_artifacts("")[0].version
        passage_vectors.build_vectors(source._index(), version, encoder=FakeEncoder())
        options = ["--questions", str(path), "--transfer-from", str(reference)]
        return diagnostic.main([str(target), *options])

    return run


def test_transfer_to_the_same_corpus_changes_no_count(
    corpus, vectors, transfer, tmp_path, capsys
):
    assert transfer(DOCUMENTS) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    direct = diagnostic.compare(
        LocalCorpusEvidenceSource(corpus), tmp_path / "questions.json"
    )
    assert report["protocol"] == diagnostic.TRANSFER_PROTOCOL != direct["protocol"]
    digest = sha256(corpus.read_bytes()).hexdigest()
    assert report["versions"] == direct["versions"] | {"reference-corpus": digest}
    assert report["transfer"] == {
        "works": 2,
        "verified": 2,
        "missing": 0,
        "changed": 0,
    }
    assert "transfer" not in direct
    for key in ("overall", "fields", "per_field"):
        assert report[key] == direct[key]
    private = [row[key] for row in DOCUMENTS for key in ("id", "title", "text")]
    private += ["private-", "leuchtet", "cellulose"]
    assert not [value for value in private if value in output]


@pytest.mark.parametrize(
    ("change", "counts"),
    [
        (None, {"missing": 1, "changed": 0}),
        ({"id": "W9"}, {"missing": 1, "changed": 0}),
        ({"field": "Physics"}, {"missing": 0, "changed": 1}),
        ({"text": "Cellulose spans were cut."}, {"missing": 0, "changed": 1}),
    ],
    ids=["removed", "other id", "field", "text"],
)
def test_unavailable_works_stay_in_the_denominator(transfer, capsys, change, counts):
    rows = [row for row in DOCUMENTS if row["id"] != "W3"]
    if change:
        rows.append(DOCUMENTS[2] | change)
    # A larger corpus may move the hash selection, but never the questions.
    rows += [document(f"N{i}", f"New {i}", "Basalt cools.") for i in range(20)]
    assert transfer(rows) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["transfer"] == {"works": 2, "verified": 1, **counts}
    assert report["overall"]["queries"] == 2
    assert report["fields"]["Arts"]["queries"] == 1
    assert report["fields"]["Arts"]["combined"]["hit@5"] == 0
    assert report["overall"]["combined"]["hit@1"] == 1


def test_transfer_keeps_the_strict_reference_checks(
    corpus, vectors, questions, transfer, tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(
        LocalCorpusEvidenceSource, "retrieve", lambda *_, **__: pytest.fail("searched")
    )
    other = tmp_path / "private-reference.jsonl"
    assert transfer(DOCUMENTS, other) == 1
    assert "reference corpus" in capsys.readouterr().err
    line = json.dumps(DOCUMENTS[0]) + "\n"
    for content in ("", line * 2, line + "{"):
        other.write_text(content, "utf-8")
        assert transfer(DOCUMENTS, other) == 1
        assert "reference corpus" in capsys.readouterr().err
    # These works exist in the target but are not the selection of the reference.
    other.write_text(line, "utf-8")
    assert transfer(DOCUMENTS, other) == 1
    output = capsys.readouterr()
    assert output.out == "" and "Questions must match" in output.err
    assert "W1" not in output.err and "private-" not in output.err
    assert diagnostic.main([str(corpus), "--transfer-from", str(corpus)]) == 1
    assert "needs a question file" in capsys.readouterr().err
