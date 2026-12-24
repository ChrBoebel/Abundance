"""Exercise the local RAG demo with synthetic passages and no network."""

import http.client
import json
from types import SimpleNamespace

import pytest

from evals import rag_demo as demo

PASSAGE = "Die Gruppe brauchte 12,5 Prozent weniger Zeit. Die Qualität blieb offen."
FIRST, SECOND = PASSAGE[:46], PASSAGE[47:]


def hit(name="note-a", passage=PASSAGE, start=100):
    return SimpleNamespace(
        document_id=name,
        title=f"Title {name}",
        url=f"https://doi.org/10.1/{name}",
        year=2024,
        license="original-note",
        passage=passage,
        start=start,
        end=start + len(passage),
        score=2.0,
    )


def output(*sentences, answerable=True):
    return json.dumps({"answerable": answerable, "sentences": list(sentences)})


def claim(*evidence, text="Die Arbeit ging 12,5 Prozent schneller."):
    return {"evidence": list(evidence or ["P1.1"]), "sentence": text}


def check(*claims, passage=PASSAGE):
    return demo.check_answer(output(*claims), demo.split_spans(0, hit(passage=passage)))


def test_evaluation_counts_ranks_coverage_and_controls():
    results = {
        "one": ["a", "b"],
        "late": ["x", "b"],
        "multi": ["a", "x"],
        "none": [],
        "bad": ["x"],
    }
    questions = [
        {"question": "one", "expected": ["a"]},
        {"question": "late", "expected": ["b"]},
        {"question": "multi", "expected": ["a", "b"]},
        {"question": "none", "expected": []},
        {"question": "bad", "expected": []},
    ]
    report = demo.evaluate(questions, lambda q: [hit(name) for name in results[q]])
    assert report["hit@1"] == (2, 3)
    assert report["hit@3"] == (3, 3)
    assert report["multi_source_coverage@3"] == (1, 2)
    assert report["empty_negative_controls"] == (1, 2)
    assert [item["question"] for item in report["failures"]] == ["late", "multi", "bad"]
    text = demo.render_evaluation(report)
    assert "kein unabhängiger Benchmark" in text and "66,7 %" in text


def test_fourth_result_does_not_count():
    question = [{"question": "q", "expected": ["d"]}]
    report = demo.evaluate(question, lambda _: [hit(name) for name in "abcd"])
    assert report["hit@3"] == (0, 1)


def test_spans_are_exact_and_never_cut_numbers_dates_or_initials():
    passage = (
        "Am 3. Mai 2024. Danach nahmen 1.612 Personen teil, z. B. Ärzte. "
        "15 von J. Doe geprüfte Werte lagen bei 2,5 Prozent! Offen?"
    )
    spans = demo.split_spans(1, hit(passage=passage))
    assert {label: span.text for label, span in spans.items()} == {
        "P2.1": "Am 3. Mai 2024.",
        "P2.2": "Danach nahmen 1.612 Personen teil, z. B. Ärzte.",
        "P2.3": "15 von J. Doe geprüfte Werte lagen bei 2,5 Prozent!",
        "P2.4": "Offen?",
    }
    for span in spans.values():
        assert passage[span.start - 100 : span.end - 100] == span.text


def test_only_relevant_passages_reach_the_answer_request():
    hits, requests = [hit(), hit("note-b")], []

    def call(body):
        requests.append(json.loads(body["messages"][1]["content"])["evidence"])
        if len(requests) < 3:
            return json.dumps({"answerable": "P2.1" in requests[-1]})
        return output(claim("P2.2", "P2.1"))

    result = demo.answer("Frage?", hits, call)
    assert [list(item) for item in requests] == [
        ["P1.1", "P1.2"],
        ["P2.1", "P2.2"],
        ["P2.1", "P2.2"],
    ]
    (statement,) = result.statements
    assert [(s.text, s.start, s.end) for s in statement.spans] == [
        (FIRST, 100, 146),
        (SECOND, 147, 100 + len(PASSAGE)),
    ]
    text = demo.render_answer(result, hits)
    assert hits[1].url in text and hits[0].url not in text
    assert "keine semantische Prüfung" in text


def test_irrelevant_passages_end_without_generation():
    calls = []
    result = demo.answer(
        "Frage?", [hit()], lambda body: calls.append(body) or '{"answerable": false}'
    )
    assert result.abstained and len(calls) == 1
    assert "nicht beantwortbar" in demo.render_answer(result, [hit()])


@pytest.mark.parametrize(
    "bad",
    [
        claim("P3.1"),
        claim("P1.1", "P1.2", "P1.1"),
        {**claim(), "evidence": []},
        {**claim(), "evidence": "P1.1"},
        {**claim(), "evidence": [["P1.1"]]},
        claim("P1.2"),
        claim(text="Die Arbeit ging 13,5 Prozent schneller."),
        claim(text="Die Arbeit ging 2,5 Prozent schneller."),
        claim(text="Die Zeit sank um 12,5 Prozentpunkte."),
        claim(text="Die Zeit sank um 12,5 Minuten."),
        claim(text="Die Zeit sank um 12,5 Prozent in zwei Gruppen."),
        claim(text=" "),
        claim(text="Siehe https://example.org dazu."),
        claim(text="Laut P1.2 ging es schneller."),
        claim(text="Farbe \x1b[31m rot"),
        {"evidence": ["P1.1"]},
        "text",
    ],
)
def test_unsupported_sentences_are_discarded(bad):
    result = check(bad, claim())
    assert len(result.statements) == len(result.rejected) == 1


def test_measured_level_is_not_accepted_as_a_change():
    passage = "Mit Gerät dauerte es 40 Minuten. Das sind 20 Prozent weniger Zeit."
    level = claim("P1.1", "P1.2", text="Das Gerät spart 40 Minuten.")
    change = claim("P1.1", "P1.2", text="Das Gerät spart 20 Prozent der Zeit.")
    plain = claim("P1.1", text="Mit Gerät dauerte es 40 Minuten.")
    result = check(level, change, plain, passage=passage)
    assert [item.text for item in result.statements] == [
        change["sentence"],
        plain["sentence"],
    ]
    assert result.rejected == ("Messwert als Veränderung ausgegeben",)


def test_decimal_separator_and_percent_sign_may_differ():
    result = check(
        claim(text="Es waren 12,5 Prozent."), passage="It was 12.5% less time."
    )
    assert len(result.statements) == 1


def test_no_valid_sentence_is_not_an_abstention():
    result = check(claim("P1.2"))
    assert not result.statements and not result.abstained
    assert "Kein Satz mit gültigem Beleg" in demo.render_answer(result, [hit()])


def test_abstention_overrides_sentences():
    spans = demo.split_spans(0, hit())
    result = demo.check_answer(output(claim(), answerable=False), spans)
    assert result.abstained and not result.statements


def test_empty_retrieval_never_calls_the_model():
    result = demo.answer("Frage?", [], lambda _: pytest.fail("model was called"))
    assert result.abstained
    assert "kein Modell aufgerufen" in demo.render_answer(result, [])


@pytest.mark.parametrize(
    "content", ["", "[]", "null", "{}", '{"answerable": 1, "sentences": []}']
)
def test_malformed_output_fails_without_echoing_it(content):
    with pytest.raises(demo.GenerationError):
        demo.check_answer(content, demo.split_spans(0, hit()))


class FakeConnection:
    """Record one request in place of a socket."""

    calls: list = []
    status = 200
    payload = b""

    def __init__(self, host, port, timeout):
        self.target = (host, port)

    def request(self, method, path, body, headers):
        self.calls.append((self.target, method, path, json.loads(body), headers))

    def getresponse(self):
        return SimpleNamespace(
            status=self.status, read=lambda size: self.payload[:size]
        )

    def close(self):
        pass


@pytest.fixture
def server(monkeypatch):
    fake = type("Fake", (FakeConnection,), {"calls": []})
    monkeypatch.setattr(http.client, "HTTPConnection", fake)
    monkeypatch.setenv("http_proxy", "http://proxy.invalid:1")
    return fake


def completion(content, reason="stop"):
    choice = {"message": {"content": content}, "finish_reason": reason}
    return json.dumps({"choices": [choice]}).encode()


def test_request_stays_on_loopback_without_credentials(server):
    server.payload = completion("ok")
    body = demo.answer_request("Frage?", demo.split_spans(1, hit()))
    assert demo.complete(body, 9000) == "ok"
    ((target, method, path, body, headers),) = server.calls
    assert (target, method, path) == (
        ("127.0.0.1", 9000),
        "POST",
        "/v1/chat/completions",
    )
    assert headers == {"Content-Type": "application/json"}
    assert body["model"] == "qwen3-local" and body["temperature"] == 0
    schema = body["response_format"]["json_schema"]["schema"]
    claims = schema["anyOf"][0]["properties"]["sentences"]
    assert claims["minItems"] == 1
    assert claims["items"]["properties"]["evidence"]["items"]["enum"] == [
        "P2.1",
        "P2.2",
    ]


@pytest.mark.parametrize("status", [302, 500])
def test_redirects_and_errors_end_after_one_request(server, status):
    server.status = status
    with pytest.raises(demo.GenerationError, match=str(status)):
        demo.complete({})
    assert len(server.calls) == 1


@pytest.mark.parametrize(
    "payload",
    [b"no json", b"{}", completion("cut", "length"), completion(None), b"x" * 200_001],
    ids=["text", "empty", "length", "null", "large"],
)
def test_unusable_responses_fail(server, payload):
    server.payload = payload
    with pytest.raises(demo.GenerationError):
        demo.complete({})


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--evaluate", "--generate"],
        ["--evaluate", "--question", "x"],
        ["--question", "x", "--port", "0"],
        ["--question", "x", "--port", "example.org"],
    ],
)
def test_invalid_arguments_stop_before_retrieval(arguments):
    with pytest.raises(SystemExit) as error:
        demo.main(arguments)
    assert error.value.code == 2


@pytest.mark.parametrize(
    ("args", "expected"),
    [([], "rag_questions.json (24)"), (["transfer"], "rag_transfer.json (16)")],
)
def test_evaluate_selects_frozen_questions_offline(
    args, expected, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path))
    assert demo.main(["--evaluate", *args]) == 0
    assert expected in capsys.readouterr().out


def test_transfer_questions_have_distinct_known_targets_and_six_controls():
    questions = json.loads(demo.TRANSFER.read_text("utf-8"))
    known = {
        json.loads(line)["id"] for line in demo.CORPUS.read_text("utf-8").splitlines()
    }
    existing = json.loads(demo.QUESTIONS.read_text("utf-8"))
    texts = {item["question"].strip().casefold() for item in questions + existing}
    assert len(texts) == len(questions) + len(existing)
    assert all(text.endswith("?") for text in texts)
    assert sum(not item["expected"] for item in questions) == 6
    targets = [key for item in questions for key in item["expected"]]
    assert len(set(targets)) == len(targets) == 10
    assert set(targets) <= known
