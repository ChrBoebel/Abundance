"""Check the citation protocol on a small synthetic catalog without a network."""

import json
import re
import socket
from collections import Counter

import numpy as np
import pytest

from abundance_research import scholar_index, scholar_multilingual
from abundance_research.domain import ResearchUnit
from abundance_research.scholar import Scholar, ScholarCatalog
from abundance_research.scholar_index import build, generation
from evals import atlas_citations as evaluation

FIELDS = ("Biology", "Energy", "Medicine")
TOPICS = ("glacier", "enzyme", "turbine", "vaccine", "orchard", "magnet", "harbor", "violin")


def paper(number, title, references=(), field="Biology", doi=None):
    return {
        "id": f"W{number}", "title": title, "year": 2020, "field": field, "citations": 0,
        "doi": f"10.1000/{number}" if doi is None else doi, "url": f"https://openalex.org/W{number}",
        "authors": ["Ada Example"], "venue": "Journal", "source": "OpenAlex",
        "openAccess": None, "keywords": [], "references": [f"W{n}" for n in references],
    }  # fmt: skip


def catalog():
    """Return 24 citing works and the works that they cite."""
    cited = [
        paper(100 + i, f"{TOPICS[i % 8].capitalize()} study number{i}", field=FIELDS[i % 3])
        for i in range(24)
    ]
    citing = [
        paper(i, f"{TOPICS[i % 8]} methods alpha{i} beta{i}", [100 + i % 24, 100 + (i + 1) % 24, 100 + (i + 8) % 24], FIELDS[i % 3])
        for i in range(24)
    ]
    return cited + citing


class StubEncoder:
    """Point every question at the first axis."""

    def __init__(self, **_):
        pass

    def encode(self, texts, *, query=False):
        return np.eye(1, scholar_multilingual.DIMENSIONS, dtype=np.float32).repeat(len(texts), 0)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SCHOLAR_DATASET", "sample")
    monkeypatch.setattr(scholar_multilingual, "Encoder", StubEncoder)
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("a connection was opened"))

    def create(papers):
        path = tmp_path / "sample.jsonl"
        path.write_text("".join(json.dumps(item) + "\n" for item in papers))
        directory = build(path, generation(path))
        # Later rows are better semantic neighbors.
        vectors = np.zeros((len(papers), scholar_multilingual.DIMENSIONS), np.float32)
        vectors[:, 0] = np.linspace(0.1, 0.9, len(papers))
        vectors[:, 1] = np.sqrt(1 - vectors[:, 0] ** 2)
        np.save(directory / scholar_multilingual.ARRAY, vectors)
        return Scholar(directory)

    return create


def test_the_rules_stay_as_announced():
    fixed = (
        evaluation.SEED, evaluation.CASES, evaluation.MIN_CITED, evaluation.THIN, evaluation.ADDED,
        evaluation.LIMIT, evaluation.MIN_THIN_CASES, evaluation.MIN_THIN_PERCENT,
        evaluation.MIN_GAIN_POINTS, evaluation.MAX_P95_MS, evaluation.PARALLEL,
    )  # fmt: skip
    assert fixed == ("atlas-citations-v1", 500, 3, 3, 3, 5, 50, 10, 5, 500, 4)
    assert len(evaluation.hint_targets()) == 780


def test_selection_is_balanced_and_does_not_depend_on_the_row_order(make):
    papers = catalog()
    cases, rejected = evaluation.select(make(papers), frozenset({"W0"}), 9)
    assert Counter(case.field for case in cases) == dict.fromkeys(FIELDS, 3)
    assert [case.field for case in cases[:3]] == list(FIELDS)
    assert all(len(case.cited) == 3 and case.key not in case.cited for case in cases)
    again, _ = evaluation.select(make(papers[::-1]), frozenset({"W0"}), 9)
    assert [case.document_id for case in again] == [case.document_id for case in cases]

    every, rejected = evaluation.select(make(papers), frozenset({"W0"}))
    assert len(every) == 23 and "W0" not in {case.document_id for case in every}
    assert rejected == {"too_few_local_citations": 24, "title_hint_target": 1}


def test_only_distinct_other_works_count_as_citations(make):
    papers = [
        paper(1, "Glacier retreat", [1, 2, 3, 4, 5]),
        paper(2, "Glacier: retreat"),  # The same work under another record.
        paper(3, "Snow cover", doi="10.1000/same"),
        paper(4, "Snow cover in winter", doi="10.1000/SAME"),
        paper(5, "Sea ice"),
        paper(6, "Snow line", [3, 5, 7]),
        paper(7, "Permafrost"),
        paper(8, "Moraine", [3, 5, 7], doi="10.1000/6"),
        paper(9, "10.1000/abc", [3, 5, 7]),
        paper(10, "Firn " * 120, [3, 5, 7]),
    ]
    cases, rejected = evaluation.select(make(papers), frozenset())
    assert len(cases) == 1 and cases[0].key == "doi:10.1000/6"
    assert cases[0].cited == {"doi:10.1000/same", "doi:10.1000/5", "doi:10.1000/7"}
    assert rejected == {"too_few_local_citations": 6, "repeated_work": 1, "unusable_title": 2}


def test_the_agent_never_sees_the_start_and_only_thin_results_grow(make):
    papers = catalog() + [paper(200 + i, f"Glacier methods report{i}") for i in range(4)]
    index = make(papers)
    cases, _ = evaluation.select(index, frozenset())
    outcomes = evaluation.run(index, cases)
    assert {outcome.thin for outcome in outcomes} == {True, False}
    for outcome in outcomes:
        agent = outcome.agent
        assert len(agent) <= evaluation.LIMIT
        for arm in (outcome.semantic, outcome.lexical):
            assert arm[: len(agent)] == agent and outcome.case.key not in arm
            assert len(set(arm)) == len(arm)
            assert len(arm) - len(agent) <= (3 if outcome.thin else 0)
        if outcome.thin:
            # The stub ranks later rows first, whatever their words are.
            assert outcome.semantic[-3:] == [f"doi:10.1000/{n}" for n in (203, 202, 201)]


def test_the_agent_answers_as_if_the_start_were_not_in_the_catalog(make):
    """Use enough equal works that a visible start would take a place."""
    papers = [paper(i, f"glacier methods report{i}") for i in range(30)]
    papers += [paper(50, "glacier methods", [1, 2, 3])]
    [case], _ = evaluation.select(make(papers), frozenset())
    index = make(papers)
    asked = []
    search = index.search
    index.search = lambda q, **options: asked.append(options) or search(q, **options)
    hidden = evaluation._WithoutStart(index, case).search("glacier methods", limit=20)
    assert len(hidden["items"]) == 20 and "W50" not in {p["id"] for p in hidden["items"]}
    assert asked == [{"limit": 20 + evaluation.SPARE}]
    assert len(evaluation.agent_keys(index, case)) == evaluation.LIMIT


def outcome(number, *, agent=0, semantic=False, lexical=False):
    case = evaluation.Case(
        unit=ResearchUnit(question=f"title {number}", purpose="test"),
        document_id=f"W{number}", key=f"start{number}", words=(), field="Biology",
        earlier=False, cited=frozenset({"cited"}),
    )  # fmt: skip
    found = [f"other{n}" for n in range(agent)]
    return evaluation.Outcome(
        case, found, found + ["cited"] * semantic, found + ["cited"] * lexical
    )


def outcomes(thin, semantic, lexical=0, total=500):
    return [
        outcome(i, agent=0 if i < thin else 5, semantic=i < semantic, lexical=i < lexical)
        for i in range(total)
    ]


@pytest.mark.parametrize(
    ("results", "p95", "verdict"),
    [
        (outcomes(50, 20), 500.0, "met"),
        (outcomes(50, 20), 500.1, "not met"),
        (outcomes(49, 49), 1.0, "inconclusive"),
        (outcomes(60, 60, total=499), 1.0, "inconclusive"),
        # Better than the agent alone, but no better than more word matches.
        (outcomes(100, 40, 40), 1.0, "not met"),
        (outcomes(400, 20), 1.0, "met"),
        (outcomes(400, 19), 1.0, "not met"),
        # Five points or more, but the interval still contains zero.
        (outcomes(50, 3), 1.0, "not met"),
        (outcomes(0, 0), 1.0, "inconclusive"),
    ],
)
def test_the_verdict_needs_every_condition(results, p95, verdict):
    found = evaluation.report(results, {"p95_ms": p95})
    assert found["verdict"] == verdict
    json.dumps(found, allow_nan=False)


def test_losses_count_against_the_gain():
    thin = [outcome(i, semantic=i < 30, lexical=30 <= i < 58) for i in range(100)]
    found = evaluation._comparison(thin, "lexical")
    assert (found["wins"], found["losses"], found["met"]) == (30, 28, False)
    assert found["difference"] == pytest.approx(0.02)


def test_percentile_is_a_measured_value():
    values = [float(n) for n in range(200, 0, -1)]
    assert evaluation.percentile(values, 95) == 190
    assert evaluation.percentile([7.0], 95) == 7


def test_the_report_has_only_aggregates_and_nothing_is_written(
    make, tmp_path, monkeypatch, capsys
):
    papers = catalog()
    make(papers)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    monkeypatch.setattr(scholar_index, "_populate", lambda *_: pytest.fail("an index was built"))
    arguments = ["program", "--data", str(tmp_path), "--titles", str(len(papers))]
    monkeypatch.setattr("sys.argv", arguments)
    evaluation.main()
    output, progress = capsys.readouterr()
    result = json.loads(output)
    assert result["selection"]["works"] == 24 and result["verdict"] == "inconclusive"
    assert result["latency"]["requests"] == 24 and result["catalog"]["works"] == 48
    for text in (output, progress):
        assert not re.search(r"\bW\d|10\.1000|doi|openalex|title:", text)
        assert not any(topic in text.lower() for topic in TOPICS)
        assert str(tmp_path) not in text
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("problem", ["size", "vectors", "index", "catalog", "record"])
def test_a_missing_part_stops_before_any_search(make, tmp_path, monkeypatch, capsys, problem):
    index = make(catalog())
    data, titles = tmp_path, 48
    if problem == "size":
        titles = 49
    elif problem == "vectors":
        next(tmp_path.glob(f"cache/*/{scholar_multilingual.ARRAY}")).unlink()
    elif problem == "index":
        monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "empty"))
    elif problem == "catalog":
        data = tmp_path / "absent"
    else:
        monkeypatch.setattr(ScholarCatalog, "current", lambda _: index)
        monkeypatch.setattr(evaluation, "hint_targets", lambda: {}["W1 secret"])
    monkeypatch.setattr(evaluation, "select", lambda *_: pytest.fail("the search started"))
    monkeypatch.setattr("sys.argv", ["program", "--data", str(data), "--titles", str(titles)])
    with pytest.raises(SystemExit):
        evaluation.main()
    captured = capsys.readouterr()
    assert captured.out == "" and str(tmp_path) not in captured.err
    assert "secret" not in captured.err
    assert not (tmp_path / "empty").exists()


def test_a_change_during_the_run_discards_the_result(make, tmp_path, monkeypatch):
    make(catalog())
    versions = iter(["first", "second"])
    monkeypatch.setattr(evaluation, "code_sha256", lambda: next(versions))
    with pytest.raises(evaluation.EvaluationError, match="changed during the run"):
        evaluation.evaluate(tmp_path, 48)


def test_a_repeated_work_is_added_once(make):
    papers = catalog() + [
        paper(300 + i, f"Unrelated record{i}", doi="10.1000/twice") for i in range(3)
    ]
    index = make(papers)
    cases, _ = evaluation.select(index, frozenset())
    found = evaluation.extra_keys(index, cases[0], "semantic", ["doi:10.1000/23"])
    assert found[0] == "doi:10.1000/twice" and len(set(found)) == 3
    assert "doi:10.1000/23" not in found
