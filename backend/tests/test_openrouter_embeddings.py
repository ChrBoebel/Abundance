"""Test the paid embedding path against a loopback server only."""

import asyncio
import json
import logging
import subprocess
import sys
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from abundance_research import bootstrap
from abundance_research.adapters import LocalCorpusEvidenceSource, openrouter_embeddings
from abundance_research.adapters import passage_vectors as pv
from abundance_research.adapters.openrouter_embeddings import SPACE, OpenRouterEncoder
from abundance_research.application.contracts import ResearchCommand
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.errors import ResearchFailure
from abundance_research.domain import (
    Claim,
    Inquiry,
    ResearchMode,
    ResearchPlan,
    ResearchReport,
)
from abundance_research.settings import AbundanceSettings

KEY = "sk-test-secret"
TOPICS = ("schlaf", "koralle", "lernen")


class Service:
    """Answer like the documented endpoint and record every request."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.status = 200
        self.cost: float | None = 1e-7
        self.change = lambda body: body

    @property
    def inputs(self) -> list[str]:
        return [text for request in self.requests for text in request["input"]]

    def respond(self, request: dict) -> dict:
        data = []
        for index, text in enumerate(request["input"]):
            row = [0.0] * SPACE.dimensions
            words = text.lower()
            row[next((i for i, topic in enumerate(TOPICS) if topic in words), 9)] = 2.0
            data.append({"object": "embedding", "index": index, "embedding": row})
        usage = {"prompt_tokens": 7, "total_tokens": 7}
        if self.cost is not None:
            usage["cost"] = self.cost
        # The order of the list is not guaranteed, only the index is.
        return self.change({"model": request["model"], "data": data[::-1], "usage": usage})


@pytest.fixture
def service(monkeypatch):
    state = Service()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.requests.append(body)
            state.headers.append(dict(self.headers))
            content = json.dumps(state.respond(body)).encode()
            if state.status != 200:
                content = f"private provider body {KEY}".encode()
            self.send_response(state.status)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args):
            pass

    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{server.server_port}/api/v1"
    yield state
    server.shutdown()
    server.server_close()
    thread.join(5)


def encoder(service: Service, **options) -> OpenRouterEncoder:
    return OpenRouterEncoder(KEY, base_url=service.url, timeout_seconds=5, **options)


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "vectors"
    monkeypatch.setenv("RAG_VECTOR_DIR", str(directory))
    return directory


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    return write(tmp_path / "notes.jsonl")


def write(path: Path, license: str = "original-note") -> Path:
    texts = ["Schlaf festigt das Gedächtnis.", "Die Koralle bleicht bei Hitze aus."]
    texts += [f"Notiz {i} behandelt ein anderes Thema." for i in range(14)]
    rows = [
        {
            "id": f"note-{i}", "title": f"Study {i}", "url": f"https://doi.org/10.1/{i}", "year": 2020,
            "authors": [], "field": "x", "license": license, "text": text,
        }
        for i, text in enumerate(texts)
    ]  # fmt: skip
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def build(notes: Path, service: Service, monkeypatch, limit: str = "0.01") -> int:
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    original = OpenRouterEncoder.__init__

    def local(self, api_key, **options):
        original(self, api_key, **{**options, "base_url": service.url})

    with monkeypatch.context() as patch:
        patch.setattr(OpenRouterEncoder, "__init__", local)
        return pv.main([str(notes), "--provider", "openrouter", "--max-cost-usd", limit])


def test_build_sends_notes_in_five_requests_and_searches_send_only_the_question(
    notes, service, monkeypatch, capsys, cache
):
    assert build(notes, service, monkeypatch) == 0
    assert [len(request["input"]) for request in service.requests] == [8, 8, 8, 8, 8]
    assert service.requests[0]["model"] == "intfloat/multilingual-e5-large"
    assert service.requests[0]["encoding_format"] == "float"
    assert [text.startswith("query: ") for text in service.inputs] == [True] * 24 + [False] * 16
    assert all(text.startswith("passage: ") for text in service.inputs[24:])
    assert service.headers[0]["Authorization"] == f"Bearer {KEY}"
    (path,) = cache.glob("*.f32")
    assert path.stat().st_size == 16 * 1025 * 4
    assert KEY not in "".join(capsys.readouterr())

    service.requests.clear()
    source = LocalCorpusEvidenceSource(notes, embeddings=encoder(service))
    # No shared word with the note. Only the vectors can find it.
    for _ in range(2):
        assert [hit.document_id for hit in source.retrieve("Wozu Schlafforschung?")] == ["note-0"]
    assert service.inputs == ["query: Wozu Schlafforschung?"]
    assert source.observability_artifacts("")[1].version == SPACE.version
    usage = source.drain_usage()
    assert (usage.model_calls, usage.input_tokens, usage.cost_usd) == (1, 7, 1e-7)
    assert source.drain_usage().model_calls == 0


def test_local_and_online_vectors_never_mix(notes, service, monkeypatch):
    class Small:
        def encode(self, texts, *, query=False):
            rows = pv.np.zeros((len(texts), pv.DIMENSIONS), pv.np.float32)
            rows[:, 0] = 1
            return rows

    monkeypatch.setattr(pv, "_encoder", Small)
    reader = LocalCorpusEvidenceSource(notes)
    version = reader.observability_artifacts("")[0].version
    pv.build_vectors(reader._index(), version)

    online = LocalCorpusEvidenceSource(notes, embeddings=encoder(service))
    online.retrieve("Schlaf Gedächtnis")
    assert online.observability_artifacts("")[1].version == "lexical-only"
    assert service.requests == []  # Without its own file, nothing is sent.

    build(notes, service, monkeypatch)
    service.requests.clear()
    local = LocalCorpusEvidenceSource(notes)
    local.retrieve("Schlaf Gedächtnis")
    assert local.observability_artifacts("")[1].version == pv.VERSION
    assert service.requests == []


@pytest.mark.parametrize(
    ("limit", "license", "key", "message"),
    [
        ("0", "original-note", KEY, "Nothing was sent"),
        ("nan", "original-note", KEY, "Nothing was sent"),
        ("inf", "original-note", KEY, "Nothing was sent"),
        ("0.01", "cc-by", KEY, "Only corpora of original notes"),
        ("0.01", "original-note", "", "OPENROUTER_API_KEY"),
        ("0.01", "original-note", KEY + "\n", "OPENROUTER_API_KEY"),
    ],
)
def test_build_refuses_before_any_request(
    tmp_path, service, monkeypatch, capsys, limit, license, key, message
):
    notes = write(tmp_path / "other.jsonl", license)
    monkeypatch.setitem(build.__globals__, "KEY", key)
    with pytest.raises(SystemExit):
        build(notes, service, monkeypatch, limit)
    error = capsys.readouterr().err
    assert message in error and "sk-test" not in error
    assert service.requests == []


@pytest.mark.parametrize("arguments", [["--provider", "openrouter"], ["--max-cost-usd", "1"]])
def test_provider_and_limit_must_be_chosen_together(notes, arguments):
    with pytest.raises(SystemExit):
        pv.main([str(notes), *arguments])


def test_reported_cost_stops_the_next_request(service):
    client = encoder(service, max_cost_usd=2e-6)
    service.cost = 1.9e-6
    client.encode(["short"])
    with pytest.raises(pv.EmbeddingError, match="limit"):
        client.encode(["another short text"])
    assert len(service.requests) == 1


def damaged(body: dict, change: str) -> dict:
    item = body["data"][0]
    if change == "dimensions":
        item["embedding"].pop()
    elif change == "nan":
        item["embedding"][0] = float("nan")
    elif change == "zero":
        item["embedding"] = [0.0] * SPACE.dimensions
    elif change == "index":
        item["index"] = 5
    elif change == "boolean index":
        body["data"][0]["index"], body["data"][1]["index"] = True, False
    elif change == "float index":
        item["index"] = float(item["index"])
    elif change == "text values":
        item["embedding"] = [str(value) for value in item["embedding"]]
    elif change == "count":
        body["data"].append(dict(item))
    else:
        return {"error": {"message": KEY}}
    return body


@pytest.mark.parametrize("change", ["dimensions", "nan", "zero", "index", "boolean index", "float index", "text values", "count", "error"])
def test_invalid_responses_are_rejected_without_their_content(service, change):
    service.change = lambda body: damaged(body, change)
    client = encoder(service)
    with pytest.raises(pv.EmbeddingError, match="invalid embedding response") as caught:
        client.encode(["one", "two"])
    assert KEY not in str(caught.value)
    assert client.take_usage().model_calls == 1 == len(service.requests)


@pytest.mark.parametrize(
    ("status", "cost", "calls", "message"),
    [
        (429, 1e-7, (1, 0), "HTTP 429"),
        (500, 1e-7, (1, 0), "HTTP 500"),
        (307, 1e-7, (1, 0), "HTTP 307"),  # The key never follows a redirect.
        (200, 0.5, (1, 1), "reviewed price"),
    ],
)
def test_failures_are_never_retried_and_fall_back_to_lexical_search(
    notes, service, monkeypatch, caplog, status, cost, calls, message
):
    build(notes, service, monkeypatch)
    service.requests.clear()
    service.status, service.cost = status, cost
    source = LocalCorpusEvidenceSource(notes, embeddings=encoder(service))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            assert source.retrieve("Schlaf Gedächtnis")[0].document_id == "note-0"
    assert len(service.requests) == 1
    assert source.observability_artifacts("")[1].version == "lexical-only"
    usage = source.drain_usage()
    assert (usage.model_calls, usage.priced_calls) == calls
    assert message in caplog.text
    assert KEY not in caplog.text and "Gedächtnis" not in caplog.text


@pytest.mark.asyncio
async def test_run_metrics_include_and_separate_the_embedding_cost(notes, service, monkeypatch):
    class Model:
        async def create_plan(self, inquiry, *, model):
            return ResearchPlan(
                inquiry_id=inquiry.id,
                objective="x",
                research_questions=["Schlaf Gedächtnis", "Koralle Hitze"],
                falsification_questions=["Koralle bleicht"],
            )

        async def synthesize(self, inquiry, plan, evidence, *, model):
            claim = Claim(statement=evidence[0].excerpt, evidence_ids=[evidence[0].id])
            return ResearchReport(inquiry_id=inquiry.id, title="t", summary="s", claims=[claim])

    async def usage(source):
        engine = AbundanceResearchEngine(Model(), [source], Model())
        inquiry = Inquiry(question="Was bewirkt Schlaf?", mode=ResearchMode.BALANCED)
        command = ResearchCommand("run-1", inquiry, "mercury", ResearchMode.BALANCED)
        events = [event async for event in engine.stream(command)]
        assert events[-1].type == "run.completed"
        metrics = next(event for event in events if event.type == "run.metrics").data["metrics"]
        return metrics["usage"], metrics["embedding_usage"]

    build(notes, service, monkeypatch)
    service.requests.clear()
    total, embeddings = await usage(LocalCorpusEvidenceSource(notes, embeddings=encoder(service)))
    # Three planned queries and the original question, which two units share.
    assert len(service.requests) == 4 and len(set(service.inputs)) == 4
    assert total == embeddings
    assert embeddings["model_calls"] == 4
    assert embeddings["cost_usd"] == pytest.approx(4e-7)

    _, embeddings = await usage(LocalCorpusEvidenceSource(notes))
    assert embeddings["model_calls"] == 0 and embeddings["cost_usd"] is None


@pytest.mark.parametrize(
    "question",
    ["Schlaf " * 1200, "Schlaf " + "😀" * 8000, "Schlaf" + "x" * 8000, "Schlaf \ufdfa" * 400, "Schlaf \ud800"],
    ids=["words", "emoji", "one-word", "expanding", "surrogate"],
)
def test_long_question_is_shortened_and_the_next_search_still_works(
    notes, service, monkeypatch, question
):
    build(notes, service, monkeypatch)
    service.requests.clear()
    source = LocalCorpusEvidenceSource(notes, embeddings=encoder(service))
    source.retrieve(question)
    source.retrieve("Wozu Schlafforschung?")

    sent, following = service.inputs
    # Every token covers at least one normalized character.
    assert len(unicodedata.normalize("NFKC", sent)) + 3 <= 512
    assert sent.startswith("query: Schlaf")
    assert following == "query: Wozu Schlafforschung?"
    assert source.observability_artifacts("")[1].version == SPACE.version


def test_ordinary_questions_are_sent_in_full_and_never_kept_readable(service):
    client = encoder(service)
    question = ("Schlaf und Lernen " * 40)[:500].rstrip()
    client.encode([question], query=True)
    assert service.inputs == [f"query: {question}"]
    assert all(isinstance(key, bytes) for key in client._questions)
    assert "Schlaf" not in repr(vars(client))


@pytest.mark.parametrize("tokens", [0, 900])
def test_possibly_truncated_passages_stop_the_build(service, tokens):
    def report(body):
        body["usage"]["prompt_tokens"] = tokens
        return body

    service.change = report
    with pytest.raises(pv.EmbeddingError, match="exceed the context"):
        encoder(service).encode(["short", "long " * 200])


def test_another_response_model_is_rejected(service):
    service.change = lambda body: {**body, "model": "other/model"}
    with pytest.raises(pv.EmbeddingError, match="another embedding model"):
        encoder(service).encode(["one"])


@pytest.mark.asyncio
async def test_cancelled_waiting_search_sends_nothing_and_usage_stays_bounded(
    notes, service, monkeypatch
):
    from abundance_research.adapters import local_corpus
    from abundance_research.domain import ResearchUnit

    build(notes, service, monkeypatch)
    service.requests.clear()
    source = LocalCorpusEvidenceSource(notes, embeddings=encoder(service))
    source.retrieve("Koralle")
    monkeypatch.setattr(local_corpus, "_MAX_USAGE_ENTRIES", 3)
    unit = ResearchUnit(question="Schlaf Gedächtnis", purpose="test")
    with source._lock:
        waiting = asyncio.create_task(source.search(unit, max_results=3))
        await asyncio.sleep(0.05)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
    # This search queues behind the abandoned one and finds the index usable.
    for i in range(6):
        await source.search(unit.model_copy(update={"id": f"unit-{i}", "question": f"Schlaf {i}"}), max_results=3)
    assert "query: Schlaf Gedächtnis" not in service.inputs
    assert len(source._usage) == 3


def test_build_command_starts_without_warnings(notes, cache):
    result = subprocess.run(
        [sys.executable, "-W", "error", "-m", "abundance_research.adapters.passage_vectors", str(notes),
         "--provider", "openrouter", "--max-cost-usd", "0"],
        capture_output=True, text=True, timeout=60, env={"PYTHONPATH": "src", "RAG_VECTOR_DIR": str(cache)},
    )  # fmt: skip
    assert "Nothing was sent" in result.stderr
    assert "Warning" not in result.stderr


def test_online_embeddings_require_an_explicit_setting(notes, monkeypatch):
    def source(**values):
        environment = {"ABUNDANCE_RETRIEVAL_MODE": "local", "ABUNDANCE_RAG_CORPUS": str(notes), **values}
        return bootstrap.build_evidence_sources(
            AbundanceSettings.from_environment(environment), environment
        )[0]

    assert source(OPENROUTER_API_KEY=KEY)._embeddings is None
    chosen = source(OPENROUTER_API_KEY=KEY, ABUNDANCE_RAG_EMBEDDINGS="openrouter")._embeddings
    assert chosen._url == "https://openrouter.ai/api/v1/embeddings"
    with pytest.raises(ResearchFailure) as caught:
        source(ABUNDANCE_RAG_EMBEDDINGS="openrouter")
    assert caught.value.code.value == "configuration_error"
    with pytest.raises(pv.EmbeddingError):
        OpenRouterEncoder(KEY, base_url="http://example.org/api/v1")
    assert openrouter_embeddings.BASE_URL.startswith("https://")
