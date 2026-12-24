"""Test the embedding comparison with synthetic vectors and no provider."""

import json
from hashlib import sha256

import numpy as np
import pytest

from abundance_research.adapters import passage_vectors as pv
from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.adapters.openrouter_embeddings import SPACE, OpenRouterEncoder
from evals import embedding_comparison as comparison

LIVE = ["--live-openrouter", "--max-cost-usd", "0.01"]
KEY = "sk-test-secret"


class Encoder:
    """Give every text its own fixed direction."""

    def __init__(self, dimensions):
        self.dimensions = dimensions
        self.broken = False

    def encode(self, texts, *, query=False):
        if self.broken:
            raise RuntimeError("private detail")
        rows = np.zeros((len(texts), self.dimensions), np.float32)
        for row, text in zip(rows, texts):
            row[int(sha256(text.encode()).hexdigest(), 16) % self.dimensions] = 1
        return rows


@pytest.fixture
def local(monkeypatch, tmp_path):
    """Build both synthetic vector files in a private directory."""
    encoder = Encoder(pv.DIMENSIONS)
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path))
    monkeypatch.delenv("RAG_INDEX_DIR", raising=False)
    monkeypatch.setattr(pv, "_encoder", lambda: encoder)
    source = LocalCorpusEvidenceSource(comparison.CORPUS)
    version = source.observability_artifacts("")[0].version
    db = source._index()
    encoder.files = [
        pv.build_vectors(db, version, encoder=encoder),
        pv.build_vectors(db, version, encoder=Encoder(SPACE.dimensions), space=SPACE),
    ]
    return encoder


@pytest.fixture
def requests(monkeypatch):
    """Replace the only method that opens a connection."""
    sent = []

    def send(_, texts):
        sent.append(texts)
        if len(sent) == requests_fail_at[0]:
            raise pv.EmbeddingError("OpenRouter embeddings failed (HTTP 500)")
        vectors = Encoder(SPACE.dimensions).encode(texts).tolist()
        data = [{"index": i, "embedding": row} for i, row in enumerate(vectors)]
        return {"data": data, "usage": {"prompt_tokens": 100, "cost": 1e-6}}

    requests_fail_at = [0]
    monkeypatch.setattr(OpenRouterEncoder, "_send", send)
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    return sent, requests_fail_at


def test_default_run_is_offline_and_prints_only_counts(
    local, requests, monkeypatch, capsys
):
    assert comparison.main([]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == 5 and "OpenRouter" not in out and requests[0] == []
    assert all(line.count("/") == 4 for line in lines[1:])
    assert "note-" not in out and "http" not in out and "?" not in out
    # The lexical baseline is the same when no vectors exist beside it.
    monkeypatch.setenv("RAG_VECTOR_DIR", str(local.files[0].parent / "empty"))
    source = LocalCorpusEvidenceSource(comparison.CORPUS)
    comparison.report("FTS5", comparison.load(), source, None)
    assert capsys.readouterr().out.splitlines() == lines[1:3] != lines[3:5]


def test_live_run_sends_each_fixed_question_once(local, requests, capsys):
    assert comparison.main(LIVE) == 0
    sent, _ = requests
    expected = [
        "query: " + item["question"]
        for items in comparison.load().values()
        for item in items
    ]
    assert (
        len(expected) == 40 and [text for batch in sent for text in batch] == expected
    )
    assert [len(batch) for batch in sent] == [8] * 5
    captured = capsys.readouterr()
    assert captured.out.count("E5-large") == 2
    assert "5 requests, 500 tokens, cost 0.00000500 USD" in captured.out
    assert KEY not in captured.out + captured.err


@pytest.mark.parametrize("problem", ["key", "budget", "nan", "large", "small", "hash"])
def test_every_check_precedes_the_first_request(
    local, requests, monkeypatch, capsys, problem
):
    arguments = LIVE
    if problem == "key":
        monkeypatch.delenv("OPENROUTER_API_KEY")
    elif problem in {"budget", "nan"}:
        arguments = [*LIVE[:2], "nan" if problem == "nan" else "0.000001"]
    elif problem == "hash":
        monkeypatch.setitem(comparison.SHA256, "rag_transfer.json", "0" * 64)
    else:
        local.files[problem == "large"].unlink()
    assert comparison.main(arguments) == 1
    captured = capsys.readouterr()
    assert requests[0] == [] and captured.out == ""
    assert (
        captured.err.startswith("Error: ")
        and str(local.files[0].parent) not in captured.err
    )


def test_failed_request_is_not_repeated_and_its_cost_stays_unknown(
    local, requests, capsys
):
    sent, fail_at = requests
    fail_at[0] = 2
    assert comparison.main(LIVE) == 1
    out = capsys.readouterr().out
    assert len(sent) == 2 and "E5-large" not in out
    assert "2 requests, 100 tokens, cost unknown" in out


def test_lexical_fallback_is_not_reported_as_e5(local, requests, capsys):
    local.broken = True
    assert comparison.main(LIVE) == 1
    captured = capsys.readouterr()
    assert "E5" not in captured.out and "fell back" in captured.err
    assert requests[0] == [] and "private detail" not in captured.err


@pytest.mark.parametrize("arguments", [LIVE[:1], LIVE[1:]])
def test_paid_run_needs_both_options(arguments):
    with pytest.raises(SystemExit) as error:
        comparison.main(arguments)
    assert error.value.code == 2


def test_fixed_sets_have_the_documented_size():
    sizes = {name: len(items) for name, items in comparison.load().items()}
    assert sizes == {"questions": 24, "transfer": 16}
    assert json.dumps(comparison.load()).count('"expected": []') == 12
