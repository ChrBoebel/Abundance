"""Check the offline readiness command with small prepared indexes and no network."""

import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import backend_server
from abundance_research import scholar_multilingual
from abundance_research.adapters import local_corpus, passage_vectors
from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
from abundance_research.adapters.openrouter_embeddings import SPACE, OpenRouterEncoder
from abundance_research.adapters.text_exclusions import TextExclusions
from abundance_research.scholar_index import build, generation
from scripts import check_atlas

DATA = Path(check_atlas.BACKEND) / "data"
NOTES = DATA / "rag-sample.jsonl"
TITLES, ABSTRACTS = 1008, 3
COMMAND = ["--titles", str(TITLES), "--abstracts", str(ABSTRACTS)]
SECRET = "never-print-this-value"


class StubEncoder:
    """Return the same unit vector for every text."""

    def __init__(self, dimensions=scholar_multilingual.DIMENSIONS):
        self.dimensions = dimensions

    def encode(self, texts, *, query=False):
        return np.eye(1, self.dimensions, dtype=np.float32).repeat(len(texts), axis=0)


def prepare(path, encoder, space=None):
    source = LocalCorpusEvidenceSource(path)
    version = source.observability_artifacts("")[0].version
    with source._lock:
        db = source._index()
        return passage_vectors.build_vectors(db, version, encoder=encoder, space=space, workers=1)


@pytest.fixture(scope="module")
def catalog_cache(tmp_path_factory):
    """Build the bundled sample once, because the SVD takes longest."""
    root = tmp_path_factory.mktemp("catalog")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCHOLAR_CACHE_DIR", str(root))
        path = DATA / "sample.jsonl"
        directory = build(path, generation(path))
    vectors = np.zeros((TITLES, scholar_multilingual.DIMENSIONS), np.float32)
    np.save(directory / scholar_multilingual.ARRAY, vectors)
    return directory


@pytest.fixture
def prepared(tmp_path, monkeypatch, catalog_cache):
    """Prepare all indexes as an operator would and block every connection."""
    corpus = tmp_path / "abstracts.jsonl"
    rows = [json.loads(line) for line in NOTES.read_text("utf-8").splitlines()[:ABSTRACTS]]
    corpus.write_text("".join(json.dumps(row | {"license": "cc-by"}) + "\n" for row in rows))
    for name, value in {
        "ABUNDANCE_RETRIEVAL_MODE": "hybrid",
        "ABUNDANCE_CLAIM_VERIFICATION_MODE": "on",
        "ABUNDANCE_RAG_EMBEDDINGS": "openrouter",
        "ABUNDANCE_RAG_CORPUS": str(corpus),
        "ABUNDANCE_DATABASE_URL": "",
        "OPENROUTER_API_KEY": SECRET,
        "TAVILY_API_KEY": SECRET,
        "RAG_INDEX_DIR": str(tmp_path / "index"),
        "RAG_VECTOR_DIR": str(tmp_path / "vectors"),
        "SCHOLAR_CACHE_DIR": str(catalog_cache.parent),
        "SCHOLAR_DATASET": "sample",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(scholar_multilingual, "Encoder", StubEncoder)
    monkeypatch.setattr(passage_vectors, "_encoder", StubEncoder)
    scanned = TextExclusions("v1-test", {}, 0)
    monkeypatch.setattr(local_corpus, "load_exclusions", lambda _: scanned)
    vectors = {
        "notes": prepare(NOTES, StubEncoder(SPACE.dimensions), SPACE),
        "abstracts": prepare(corpus, StubEncoder()),
    }

    def offline(*_, **__):
        pytest.fail("a connection was opened")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(OpenRouterEncoder, "encode", offline)
    return {**vectors, "corpus": corpus, "root": tmp_path, "titles": catalog_cache}


def files(root):
    return {path: path.stat().st_mtime_ns for path in sorted(root.rglob("*")) if path.is_file()}


def test_prepared_indexes_are_ready_and_stay_unchanged(prepared, capsys):
    before = files(prepared["root"]), files(prepared["titles"].parent)
    assert check_atlas.main(COMMAND) == 0
    output = capsys.readouterr().out
    assert [line.split()[0] for line in output.splitlines()[1:]] == ["ok", "ok", "ok", "READY"]
    assert "16 notes with openrouter" in output and "1,008 works with SVD and E5" in output
    assert (files(prepared["root"]), files(prepared["titles"].parent)) == before


@pytest.mark.parametrize("damage", ["missing", "short"])
@pytest.mark.parametrize("name", ["notes", "abstracts"])
def test_missing_or_damaged_vectors_are_named(prepared, capsys, name, damage):
    if damage == "missing":
        prepared[name].unlink()
    else:
        prepared[name].write_bytes(prepared[name].read_bytes()[:-4])
    assert check_atlas.main(COMMAND) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if line.startswith("NOT READY")][0].startswith(
        f"NOT READY  {name}: the vectors"
    )


def test_nothing_is_built_if_the_indexes_are_missing(prepared, monkeypatch, capsys):
    for path in (prepared["root"] / "index").iterdir():
        path.unlink()
    empty = prepared["root"] / "empty"
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(empty))
    assert check_atlas.main(COMMAND) == 1
    output = capsys.readouterr().out
    assert output.count("NOT READY") == 4 and "title index is missing" in output
    assert not files(prepared["root"] / "index") and not files(empty)


def test_a_damaged_lexical_index_is_kept_and_reported(prepared, capsys):
    paths = list((prepared["root"] / "index").iterdir())
    for path in paths:
        path.chmod(0o600)
        path.write_bytes(path.read_bytes() + b"x")
    before = files(prepared["root"])
    assert check_atlas.main(COMMAND) == 1
    assert capsys.readouterr().out.count("stored word index") == 2
    assert files(prepared["root"]) == before


def test_missing_title_vectors_and_other_sizes_are_not_ready(prepared, monkeypatch, capsys):
    monkeypatch.setattr(scholar_multilingual, "ARRAY", "absent.npy")
    monkeypatch.setattr("abundance_research.scholar.ARRAY", "absent.npy")
    assert check_atlas.main(COMMAND) == 1
    assert "E5 title vectors" in capsys.readouterr().out
    assert check_atlas.main(["--titles", "7", "--abstracts", "4"]) == 1
    output = capsys.readouterr().out
    assert "1,008 works instead of 7" in output and "3 abstracts instead of 4" in output


def test_a_corpus_that_was_never_scanned_is_not_ready(prepared, monkeypatch, capsys):
    monkeypatch.setattr(local_corpus, "load_exclusions", lambda _: None)
    assert check_atlas.main(COMMAND) == 1
    assert "never scanned" in capsys.readouterr().out


def test_settings_are_named_before_any_file_is_opened(prepared, monkeypatch, capsys):
    monkeypatch.setattr(check_atlas, "open_all", lambda *_: pytest.fail("files were opened"))
    monkeypatch.setenv("ABUNDANCE_RAG_EMBEDDINGS", "local")
    monkeypatch.setenv("ABUNDANCE_INTERNAL_API_TOKEN", SECRET)
    monkeypatch.delenv("ABUNDANCE_RAG_CORPUS")
    monkeypatch.setenv("RAG_INDEX_DIR", str(prepared["root"] / "absent"))
    assert check_atlas.main(COMMAND) == 1
    monkeypatch.setenv("ABUNDANCE_RETRIEVAL_MODE", SECRET)
    assert check_atlas.main(COMMAND) == 1
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "NOT READY  settings: ABUNDANCE_RAG_EMBEDDINGS must be openrouter",
        "NOT READY  settings: ABUNDANCE_RAG_CORPUS is not set",
        "NOT READY  settings: RAG_INDEX_DIR names no existing directory",
        "NOT READY  settings: ABUNDANCE_RETRIEVAL_MODE is invalid",
    ]
    assert SECRET not in captured.out + captured.err
    assert not (prepared["root"] / "absent").exists()


@pytest.mark.parametrize("part", ["papers.db", "filters-v2.npz", "vocabulary.json"])
def test_a_partial_title_index_is_neither_completed_nor_replaced(
    prepared, monkeypatch, capsys, part
):
    copy = prepared["root"] / "partial" / prepared["titles"].name
    shutil.copytree(prepared["titles"], copy, ignore=shutil.ignore_patterns(part))
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(copy.parent))
    before = files(prepared["root"])
    assert check_atlas.main(COMMAND) == 1
    assert "NOT READY  titles: the catalog or its title index" in capsys.readouterr().out
    assert files(prepared["root"]) == before


def test_the_check_alone_never_imports_the_server(tmp_path):
    """Importing it would read `.env`. Run in a new process with rejected values."""
    code = (
        "import sys; from scripts import check_atlas; "
        "code = check_atlas.main(['--titles', '1', '--abstracts', '1']); "
        "sys.exit(9 if 'backend_server' in sys.modules or 'dotenv' in sys.modules else code)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, timeout=60, cwd=check_atlas.BACKEND,
        env={
            "PYTHONPATH": f"{check_atlas.BACKEND / 'src'}:{check_atlas.BACKEND}",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(tmp_path),
            "ABUNDANCE_MAX_EVIDENCE_EXCERPT_CHARS": SECRET,
            "ABUNDANCE_INTERNAL_API_TOKEN": SECRET,
            "ABUNDANCE_DATABASE_URL": SECRET,
        },
    )  # fmt: skip
    assert result.returncode == 1 and result.stderr == ""
    assert result.stdout == (
        "NOT READY  settings: ABUNDANCE_MAX_EVIDENCE_EXCERPT_CHARS is invalid\n"
    )
    assert not list(tmp_path.iterdir())


@pytest.fixture
def served(monkeypatch):
    """Record the application instead of opening a port."""
    applications = []
    monkeypatch.setattr(backend_server, "serve", applications.append)
    return applications


def test_the_server_gets_exactly_the_indexes_that_were_checked(
    prepared, monkeypatch, capsys, served
):
    before = files(prepared["root"]), files(prepared["titles"].parent)
    assert check_atlas.main([*COMMAND, "--serve"]) == 0
    assert "READY" in capsys.readouterr().out
    [application] = served

    # From here on, opening any index again would be a mistake.
    def reopened(*_, **__):
        pytest.fail("an index was opened twice")

    monkeypatch.setattr(LocalCorpusEvidenceSource, "_build", reopened)
    monkeypatch.setattr("abundance_research.scholar.Scholar", reopened)
    with TestClient(application) as client:
        agents = application.state.engine.workflow._agents.values()
        [catalog] = [agent for agent in agents if agent.name == "catalog"]
        [passages] = [agent for agent in agents if agent.name == "passages"]
        assert catalog._catalog.current().warmed.is_set()
        assert [status.documents for status in passages.status()] == [16, ABSTRACTS]
        assert client.get("/ready").json()["corpus_kind"] == "configured"
        assert client.get("/api/v1/scholar/stats").json()["size"] == TITLES
    assert (files(prepared["root"]), files(prepared["titles"].parent)) == before


def test_nothing_is_served_if_a_part_or_a_key_is_missing(prepared, monkeypatch, capsys, served):
    prepared["abstracts"].unlink()
    assert check_atlas.main([*COMMAND, "--serve"]) == 1
    monkeypatch.setattr(check_atlas, "open_all", lambda *_: pytest.fail("files were opened"))
    monkeypatch.delenv("TAVILY_API_KEY")
    assert check_atlas.main([*COMMAND, "--serve"]) == 1
    output = capsys.readouterr().out
    assert "NOT READY  abstracts" in output and "a provider key" in output
    assert served == [] and SECRET not in output
