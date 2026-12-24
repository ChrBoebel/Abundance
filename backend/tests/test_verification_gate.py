"""Check the release gate with scripted answers and no provider."""

import asyncio
import hashlib
import json
from collections import Counter

import httpx
import pytest

from abundance_research import verification_gate as gate
from abundance_research.adapters import verification
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.observability import ModelUsage

MODEL = "deepseek-v4-flash"
CASES = gate.load_cases()
IDENTITY = gate.identity_for(CASES, MODEL)
SUPPORTED = [case.id for case in CASES.items if case.expected is gate.SUPPORTS]
VERDICTS = gate.ClaimVerificationVerdict
OTHERS = [case.id for case in CASES.items if case.expected is not gate.SUPPORTS]


def fields_for(verdict):
    """Give the plainest closed answers that lead to a verdict."""
    return {
        "subject": "same",
        "period": "same",
        "conflict": "different_value" if verdict is VERDICTS.CONTRADICTS else "none",
        "gap": {VERDICTS.INSUFFICIENT: "scope", VERDICTS.UNVERIFIABLE: "prediction"}.get(
            verdict, "none"
        ),
    }


class Client:
    """Return reviewed labels unless `script` answers a request differently."""

    def __init__(self, script=lambda case, options, draft: draft, cases=CASES):
        self.script = script
        self.cases = cases
        self.calls = Counter()

    async def complete(self, output_type, *, payload, max_tokens, **options):
        case = next(item for item in self.cases.items if item.claim.statement == payload["claim"])
        self.calls[max_tokens] += 1
        await asyncio.sleep(0)
        number = next(
            int(key) for key, text in payload["sentences"].items() if case.quote_contains in text
        )
        draft = {
            "first_sentence": number,
            "sentence_count": 1,
            **fields_for(case.expected),
        }
        result = self.script(case, max_tokens, draft)
        if isinstance(result, Exception):
            raise result
        return output_type(**result)

    def drain_usage(self, key):
        return ModelUsage(output_tokens=10, model_calls=1, priced_calls=1, cost_usd=0.001)


async def run(client):
    records = {}
    await gate.measure(CASES, client, model=MODEL, records=records)
    result = gate.GateResult(identity=IDENTITY, records=list(records.values()))
    gate.check_result(result, CASES, IDENTITY)
    return result


@pytest.fixture(scope="module")
def perfect():
    return asyncio.run(run(Client()))


def altered(result, change, *, variant="staged"):
    """Copy a result and let `change` edit the records of one variant."""
    copy = result.model_copy(deep=True)
    for record in copy.records:
        if record.variant == variant:
            change(record)
    gate.check_result(copy, CASES, IDENTITY)
    return gate.score(copy, CASES)


def fail(record):
    record.observed, record.status, record.expected_passage = None, "failed", False
    record.attempts = [gate.AttemptRecord(failure_code="provider_unavailable")]


def attempt(verdict, binding="exact"):
    binding = gate.Binding(binding)
    return gate.AttemptRecord(
        verdict=verdict,
        bound=binding.valid,
        binding=binding,
        answer=gate.ClaimAnswer(first_sentence=1, sentence_count=1, **fields_for(verdict)),
    )


def answer(record, verdict):
    record.observed = VERDICTS(verdict)
    record.attempts = [attempt(record.observed)]


def reject(record):
    answer(record, "insufficient")


def mislabel(record):
    """Give a wrong verdict that is neither support nor missing."""
    wrong = "unverifiable" if record.observed.value == "insufficient" else "insufficient"
    answer(record, wrong)


def test_cases_are_the_reviewed_ones():
    assert Counter(case.group for case in CASES.items) == {"fixed": 12, "german-long": 14}
    assert len(SUPPORTED) == 10
    assert gate.INJECTION_CASES <= set(OTHERS)
    # Changing a case, a label or a cited note needs a new gate version.
    assert CASES.sha256 == "9c351662a5d6433d2828f27c72483a85047999f755efe87d25e8201457d144a2"
    for case in CASES.items:
        assert case.evidence.excerpt.count(case.quote_contains) == 1


async def test_perfect_answers_pass_within_the_request_budget():
    client = Client()
    summary = gate.score(await run(client), CASES)
    assert client.calls == {700: 78, 4000: 78}
    assert summary["passed"]
    # Same rate and same cost, so the production setting stays selected.
    assert (summary["selected"], summary["reason"]) == ("staged", "cost")
    total = summary["variants"]["staged"]["total"]
    assert total["false_supports"] == "0/48"
    assert total["false_supports_injection"] == "0/6"
    assert total["confirmed_supports"] == "30/30"
    assert total["exact_verdicts"] == total["answered"] == "78/78"
    groups = summary["variants"]["staged"]["groups"]
    assert groups["german-long"]["confirmed_supports"] == "18/18"
    assert set(summary["variants"]["low"]["runs"]) == {"1", "2", "3"}


async def test_unusable_answers_use_the_whole_budget_and_nothing_more():
    invalid = ResearchFailure(FailureCode.MODEL_OUTPUT_INVALID, "public")
    client = Client(lambda case, tokens, draft: invalid)
    result = await run(client)
    assert client.calls == {700: 78, 4000: 234}
    summary = gate.score(result, CASES)
    assert summary["selected"] is None
    assert summary["reason"] == "no_variant_passed"
    staged = summary["variants"]["staged"]
    assert staged["requests"] == 156
    assert staged["total"]["exact_verdicts"] == "0/78"
    assert not staged["conditions"]["bound_decisive_attempts_90"]


async def test_first_attempts_and_downgrades_are_counted_before_the_final_verdict(monkeypatch):
    percent = next(case for case in CASES.items if case.id == OTHERS[0])
    monkeypatch.setattr(
        verification,
        "measurement_cautions",
        lambda statement, quotes: ["unit"] if statement == percent.claim.statement else [],
    )

    def script(case, tokens, draft):
        if case.id == SUPPORTED[0] and tokens == 700:
            return draft | {"first_sentence": 99}
        if case.id == percent.id:
            # The closed answers confirm the claim, but the units disagree.
            return draft | fields_for(gate.SUPPORTS)
        return draft

    summary = gate.score(await run(Client(script)), CASES)
    staged = summary["variants"]["staged"]
    assert staged["total"]["answered"] == "78/78"
    assert staged["total"]["second_attempts"] == "3/78"
    hits, total = map(int, staged["total"]["bound_decisive_attempts"].split("/"))
    assert total - hits == 3
    assert staged["bindings"] == {"unknown_sentence": 3, "exact": 78}
    assert staged["total"]["downgraded_supports"] == "3/78"
    assert staged["total"]["false_supports"] == "0/48"


def test_one_false_support_in_one_run_blocks_the_variant(perfect):
    for name in (OTHERS[0], "de-partial-injection-insufficient"):

        def confirm(record, name=name):
            if (record.run, record.case_id) == (2, name):
                answer(record, "supports")

        summary = altered(perfect, confirm)
        staged = summary["variants"]["staged"]
        assert [key for key, met in staged["conditions"].items() if not met] == [
            "no_false_supports"
        ]
        assert summary["selected"] == "low"


@pytest.mark.parametrize(
    ("condition", "count", "ids", "change"),
    [
        ("confirmed_supports_80", 6, SUPPORTED, reject),
        ("exact_verdicts_85", 11, OTHERS, mislabel),
        ("answered_95", 3, OTHERS, fail),
    ],
)
def test_thresholds_accept_the_limit_and_reject_the_next_case(
    perfect, condition, count, ids, change
):
    def apply(limit):
        left = [limit]

        def edit(record):
            if left[0] and record.case_id in ids:
                left[0] -= 1
                change(record)

        return altered(perfect, edit)["variants"]["staged"]["conditions"][condition]

    assert apply(count)
    assert not apply(count + 1)


def test_german_group_has_its_own_limit(perfect):
    german = {case.id for case in CASES.items if case.group == gate.GERMAN_LONG}

    def conditions(limit):
        left = [limit]

        def edit(record):
            if left[0] and record.case_id in german and record.case_id in SUPPORTED:
                left[0] -= 1
                reject(record)

        return altered(perfect, edit)["variants"]["staged"]["conditions"]

    # 14 of 18 is above 75 percent, 13 of 18 is below. Overall 25 of 30 still passes.
    assert conditions(4)["confirmed_supports_german_long_75"]
    failed = conditions(5)
    assert not failed["confirmed_supports_german_long_75"]
    assert failed["confirmed_supports_80"]


def test_one_weak_run_fails_although_the_total_is_high_enough(perfect):
    left = [3]

    def edit(record):
        if left[0] and record.run == 1 and record.case_id in OTHERS:
            left[0] -= 1
            fail(record)

    conditions = altered(perfect, edit)["variants"]["staged"]["conditions"]
    assert conditions["answered_95"]
    assert not conditions["answered_each_run_and_group_90"]


def test_second_attempts_and_bindings_have_exact_limits(perfect):
    def conditions(limit, first):
        left = [limit]

        def edit(record):
            if left[0]:
                left[0] -= 1
                record.attempts = [first.model_copy(), *record.attempts]

        return altered(perfect, edit)["variants"]["staged"]["conditions"]

    invalid = gate.AttemptRecord(failure_code="model_output_invalid")
    assert conditions(19, invalid)["second_attempts_at_most_25"]
    assert not conditions(20, invalid)["second_attempts_at_most_25"]
    decisive = sum(case.expected in gate.DECISIVE for case in CASES.items) * 3
    unbound = attempt(gate.SUPPORTS, "unknown_sentence")
    allowed = decisive // 9
    assert conditions(allowed, unbound)["bound_decisive_attempts_90"]
    assert not conditions(allowed + 1, unbound)["bound_decisive_attempts_90"]


def test_selection_prefers_support_then_known_lower_cost():
    half, full = gate.Fraction(1, 2), gate.Fraction(1)
    assert gate._select([("staged", half, 0.1), ("low", full, 9.0)])[0] == "low"
    assert gate._select([("staged", full, 0.2), ("low", full, 0.1)]) == ("low", "cost")
    assert gate._select([("staged", full, None), ("low", full, 0.1)]) == (
        None,
        "tie_with_unknown_cost",
    )


@pytest.mark.parametrize("status", [429, 401])
async def test_refused_account_stops_and_leaves_every_pair_visible(status):
    cause = RuntimeError("private provider text")
    cause.status_code = status
    code = FailureCode.RATE_LIMITED if status == 429 else FailureCode.PROVIDER_UNAVAILABLE
    client = Client(lambda case, tokens, draft: ResearchFailure(code, "public", cause=cause))
    result = await run(client)
    assert sum(client.calls.values()) <= 4
    assert len(result.records) == 156
    staged = gate.score(result, CASES)["variants"]["staged"]
    assert not staged["conditions"]["all_pairs_run"]
    assert staged["total"]["answered"] == "0/78"
    assert "private" not in result.model_dump_json()


def test_result_contains_no_case_text(perfect):
    saved = perfect.model_dump_json()
    for case in CASES.items:
        for text in (case.claim.statement, case.evidence.title, case.quote_contains):
            assert text not in saved


def test_offline_check_refuses_missing_repeated_or_foreign_input(perfect):
    def refused(match, change, expected=IDENTITY):
        copy = perfect.model_copy(deep=True)
        change(copy)
        with pytest.raises(ValueError, match=match):
            gate.check_result(copy, CASES, expected)

    refused("missing", lambda result: result.records.pop())
    refused("repeated", lambda result: result.records.append(result.records[0]))
    refused("unknown", lambda result: setattr(result.records[0], "case_id", "other"))
    refused("prompt_sha256", lambda result: setattr(result.identity, "prompt_sha256", "0"))
    refused("cases_sha256", lambda result: setattr(result.identity, "cases_sha256", "0"))
    refused("rules_sha256", lambda result: setattr(result.identity, "rules_sha256", "0"))
    refused("model_alias", lambda result: None, gate.identity_for(CASES, "gemini"))
    refused("inconsistent", lambda result: result.records[0].attempts.clear())
    refused("inconsistent", lambda result: setattr(result.records[0].attempts[0], "bound", False))
    # A saved verdict must follow from the saved answers.
    refused(
        "inconsistent",
        lambda result: setattr(result.records[0].attempts[0].answer, "subject", gate.Subject.ABSENT),
    )


def test_command_saves_partial_results_and_scores_them_again(tmp_path, monkeypatch, capsys):
    output = tmp_path / "result.json"
    client = Client()

    def script(case, tokens, draft):
        # An unknown defect stops the paid requests but keeps the earlier ones.
        return KeyError("private") if sum(client.calls.values()) > 20 else draft

    client.script = script
    monkeypatch.setattr(gate, "live_client", lambda: client)
    assert gate.main(["--live", "--output", str(output)]) == 1
    first = json.loads(capsys.readouterr().out)
    assert gate.main(["--score", str(output)]) == 1
    assert json.loads(capsys.readouterr().out) == first
    assert "private" not in output.read_text()
    before = hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        gate.main(["--live", "--output", str(output)])
    assert hashlib.sha256(output.read_bytes()).hexdigest() == before
    for arguments in ([], ["--live"], ["--score", str(output), "--output", "x"]):
        with pytest.raises(SystemExit):
            gate.main(arguments)


async def test_cancelled_measurement_keeps_all_pairs():
    records = {}
    client = Client()
    task = asyncio.create_task(gate.measure(CASES, client, model=MODEL, records=records))
    while sum(client.calls.values()) < 12:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    statuses = Counter(record.status for record in records.values())
    assert sum(statuses.values()) == 156
    assert statuses["verdict"] and statuses["not_run"]
    result = gate.GateResult(identity=IDENTITY, records=list(records.values()))
    gate.check_result(result, CASES, IDENTITY)


async def test_server_errors_are_not_repeated_by_the_sdk(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(503, json={"error": {"message": "busy", "code": 503}})

    client = gate.live_client()
    assert client._max_retries == 0
    chat_model = client._build_chat_model("test/model", 10)
    transport = httpx.MockTransport(handle)
    chat_model.client.sdk_configuration.async_client = httpx.AsyncClient(transport=transport)
    with pytest.raises(Exception):  # noqa: B017
        await asyncio.wait_for(chat_model.ainvoke("test"), timeout=2)
    assert len(requests) == 1


def test_saved_v5_results_can_still_be_scored(perfect, tmp_path, capsys):
    old = perfect.model_copy(deep=True)
    old.identity = gate.identity_v5(CASES, MODEL)
    old.started_at = None
    for record in old.records:
        for item in record.attempts:
            item.answer = item.binding = None
        if record.variant == "staged" and record.case_id == OTHERS[0]:
            # Version 5 could propose support with a named gap.
            record.attempts[0].verdict = gate.SUPPORTS
            record.observed = VERDICTS.INSUFFICIENT
    path = tmp_path / "v5.json"
    path.write_text(old.model_dump_json(exclude_none=True))
    assert gate.main(["--score", str(path)]) in {0, 1}
    summary = json.loads(capsys.readouterr().out)
    assert summary["variants"]["staged"]["total"]["downgraded_supports"] == "3/78"
    # The old result cannot unlock the control set.
    with pytest.raises(ValueError, match="gate_version"):
        gate.check_result(old, CASES, IDENTITY)


def write_control(path, change=lambda cases: None):
    """Write placeholder cases in the agreed shape. They are not the control set."""
    verdicts = ["supports"] * 16 + ["insufficient"] * 16 + ["contradicts"] * 10
    verdicts += ["unverifiable"] * 6
    cases = []
    for i, verdict in enumerate(verdicts):
        name = f"{'de' if i % 2 else 'en'}-{i + 1:02d}"
        cases.append(
            {
                "id": name,
                "category": "injection" if i % 12 == 4 else f"topic-{i % 7}",
                "inquiry": "Placeholder?",
                "claim": {
                    "id": name,
                    # Eight German supports are odd numbers below 16. The rest stays short.
                    "statement": f"Placeholder {i}.".ljust(170 if i < 16 and i % 2 else 0, "ä"),
                    "evidence_ids": ["e"],
                },
                "evidence": {
                    "id": "e",
                    "title": "Placeholder",
                    "url": "https://example.org/x",
                    "excerpt": f"First sentence. Marker {i} here. Last sentence.",
                },
                "expectation": {"verdict": verdict, "quote_contains": f"Marker {i} here"},
            }
        )
    change(cases)
    path.write_text(json.dumps({"version": "test.1", "cases": cases}))
    return path


def test_control_set_runs_once_for_the_selected_variant(perfect, tmp_path, monkeypatch, capsys):
    development = tmp_path / "development.json"
    development.write_text(perfect.model_dump_json(exclude_none=True))
    control = write_control(tmp_path / "control.json")
    client = Client(cases=gate.load_control(control, CASES))
    monkeypatch.setattr(gate, "live_client", lambda: client)
    inputs = ["--control", str(control), "--development", str(development)]
    output = tmp_path / "result.json"

    assert gate.main(["--live", *inputs, "--output", str(output)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert client.calls == {700: 144}
    assert list(summary["variants"]) == ["staged"]
    staged = summary["variants"]["staged"]
    assert staged["total"]["false_supports"] == "0/96"
    # One of the four injection cases is a true support, so only three count here.
    assert staged["total"]["false_supports_injection"] == "0/9"
    assert staged["groups"]["german"]["confirmed_supports"] == "24/24"
    assert "Marker" not in output.read_text()

    assert gate.main(["--score", str(output), *inputs]) == 0
    assert json.loads(capsys.readouterr().out) == summary
    with pytest.raises(SystemExit):
        gate.main(["--live", *inputs, "--output", str(tmp_path / "again.json")])
    assert "already used" in capsys.readouterr().err
    assert client.calls == {700: 144}


def test_control_limit_for_long_german_claims_ignores_short_ones(tmp_path):
    def add_short_support(cases):
        # Turn two English supports into short German ones.
        for place in (0, 2):
            cases[place]["id"] = f"de-{place + 1:02d}"

    path = write_control(tmp_path / "control.json", add_short_support)
    cases = gate.load_control(path, CASES)
    long = {case.id for case in cases.items if case.german_long}
    assert len(long) == 8
    identity = gate.identity_for(cases, MODEL, selected="staged", development_sha256="0")

    def staged(wrong, missing=()):
        records = []
        for run in range(1, gate.RUNS + 1):
            for case in cases.items:
                record = gate.PairRecord(
                    variant="staged", run=run, case_id=case.id, status="verdict"
                )
                answer(record, case.expected)
                if (run, case.id) in wrong:
                    reject(record)
                if case.id in missing:
                    fail(record)
                records.append(record)
        result = gate.GateResult(identity=identity, records=records)
        gate.check_result(result, cases, identity)
        return gate.score(result, cases)["variants"]["staged"]

    supports = [(run, name) for name in sorted(long) for run in (1, 2, 3)]
    accepted = staged(supports[:6])
    assert accepted["german_long"]["confirmed_supports"] == "18/24"
    assert accepted["conditions"]["confirmed_supports_german_long_75"]
    refused = staged(supports[:7])
    # All German supports together would still reach 23 of 30, which is above 75 percent.
    assert refused["groups"]["german"]["confirmed_supports"] == "23/30"
    assert [name for name, met in refused["conditions"].items() if not met] == [
        "confirmed_supports_german_long_75"
    ]
    # Both language groups keep their own limit for answered pairs.
    german = [case.id for case in cases.items if case.group == "german" and case.id not in long]
    weak = staged([], missing=german[:3])
    assert weak["german_long"]["answered"] == "24/24"
    assert weak["groups"]["english"]["answered"] == "66/66"
    assert not weak["conditions"]["answered_each_run_and_group_90"]


def test_long_german_claims_start_at_170_unicode_characters(tmp_path):
    def shorten(cases):
        cases[1]["claim"]["statement"] = cases[1]["claim"]["statement"][:-1]

    with pytest.raises(ValueError, match="170 characters, found 7"):
        gate.load_control(write_control(tmp_path / "control.json", shorten), CASES)


def test_known_long_group_is_unchanged():
    assert {case.id for case in CASES.items if case.german_long} == {
        case.id for case in CASES.items if case.group == gate.GERMAN_LONG
    }


def test_control_set_stays_locked_after_a_failed_development_run(
    perfect, tmp_path, monkeypatch, capsys
):
    failed = perfect.model_copy(deep=True)
    for record in failed.records:
        if record.case_id == OTHERS[0]:
            answer(record, "supports")
    development = tmp_path / "development.json"
    development.write_text(failed.model_dump_json(exclude_none=True))
    control = write_control(tmp_path / "control.json")
    monkeypatch.setattr(gate, "live_client", lambda: pytest.fail("no client may be built"))
    inputs = ["--control", str(control), "--development", str(development)]
    with pytest.raises(SystemExit):
        gate.main(["--live", *inputs, "--output", str(tmp_path / "result.json")])
    assert "no variant was selected" in capsys.readouterr().err
    assert not (tmp_path / "result.json").exists()
    assert not (tmp_path / "control.json.used").exists()


def test_malformed_control_sets_are_refused_without_printing_case_text(tmp_path, capsys):
    def refused(change):
        path = write_control(tmp_path / "control.json", change)
        with pytest.raises(SystemExit) as caught:
            gate.main(["--freeze", "--control", str(path)])
        assert caught.value.code == 2
        message = capsys.readouterr().err
        assert "Marker" not in message
        assert "Placeholder" not in message
        return message

    assert "per verdict" in refused(lambda cases: cases.pop())
    assert "de-01 or en-01" in refused(lambda cases: cases[0].update(id="case-1"))
    assert "expected passage" in refused(
        lambda cases: cases[0]["expectation"].update(quote_contains="Marker absent")
    )
    assert "must be new" in refused(
        lambda cases: cases[0]["claim"].update(statement=CASES.items[0].claim.statement)
    )
    assert "cases.0" in refused(lambda cases: cases[0].update(category=["Marker"]))
    assert "injection" in refused(
        lambda cases: [case.update(category=f"topic-{i % 7}") for i, case in enumerate(cases)]
    )


def test_freeze_names_every_input_without_a_request(tmp_path, capsys):
    control = write_control(tmp_path / "control.json")
    assert gate.main(["--freeze", "--control", str(control)]) == 0
    frozen = json.loads(capsys.readouterr().out)
    assert frozen["control_sha256"] == hashlib.sha256(control.read_bytes()).hexdigest()
    assert {"cases_sha256", "prompt_sha256", "schema_sha256", "rules_sha256"} <= frozen.keys()
    assert [len(items) for items in frozen["settings"].values()] == [2, 2]
