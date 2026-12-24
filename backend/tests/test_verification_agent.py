"""Check the verification agent with scripted answers and no provider."""

import asyncio
import json
from itertools import product

import httpx
import pytest

from abundance_research.adapters.openrouter_client import OpenRouterClient
from abundance_research.adapters.verification import (
    PROMPT_VERSION,
    WITH_REASONING,
    WITHOUT_REASONING,
    Binding,
    ClaimAnswer,
    ClaimVerificationAgent,
    Conflict,
    EvidenceGap,
    Period,
    Subject,
    check_binding,
    derive_verdict,
)
from abundance_research.application.claim_verification import (
    PartialClaimVerifications,
    claim_outcomes,
    summarize_claim_verifications,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.domain import (
    Claim,
    ClaimVerificationVerdict,
    EvidenceRecord,
    Inquiry,
    ResearchReport,
)

TEXT = "The trial had 40 sites. Costs fell by 12 percent. Quality was not measured."


def answer(verdict="supports", first=2, last=None, **fields):
    """Give the plainest closed answers that lead to a verdict."""
    fixed = {
        "supports": {},
        "contradicts": {"conflict": "different_value"},
        "insufficient": {"gap": "scope"},
        "unverifiable": {"gap": "prediction"},
    }[verdict]
    return ClaimAnswer(
        **{
            "first_sentence": first,
            "sentence_count": (last or first) - first + 1,
            "subject": "same",
            "period": "same",
            "conflict": "none",
            "gap": "none",
            **fixed,
            **fields,
        }
    )


def failure(code, *, status=None, retryable=False):
    cause = RuntimeError("private provider text")
    cause.status_code = status
    return ResearchFailure(code, "public", retryable=retryable, cause=cause)


def invalid():
    return ResearchFailure(FailureCode.MODEL_OUTPUT_INVALID, "public")


def report_of(count, *, quotes=None, text=TEXT):
    evidence = [
        EvidenceRecord(
            id=f"ev-{i}", title=f"Source {i}", url=f"https://example.org/{i}", excerpt=text
        )
        for i in range(count)
    ]
    claims = [
        Claim(
            id=f"c-{i}",
            statement=f"Aussage {i}: Die Kosten sanken um 12 Prozent.",
            evidence_ids=[f"ev-{i}"],
            quotes=quotes or {},
        )
        for i in range(count)
    ]
    return ResearchReport(
        inquiry_id="inq", title="T", summary="S", claims=claims, evidence=evidence
    )


class Client:
    """Answer by claim number. A list is used up call by call."""

    def __init__(self, script=None, delay=0.0):
        self.script = script or {}
        self.delay = delay
        self.calls = []
        self.active = self.peak = self.finished = 0

    async def complete(self, output_type, **options):
        assert issubclass(output_type, ClaimAnswer)
        number = int(options["payload"]["claim"].split(":")[0].split()[-1])
        self.calls.append((number, options))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
            result = self.script.get(number, answer())
            if isinstance(result, list):
                result = result.pop(0)
            if result == "hang":
                await asyncio.sleep(60)
            if isinstance(result, Exception):
                raise result
            self.finished += 1
            return result
        finally:
            self.active -= 1


async def verify(client, report, **options):
    agent = ClaimVerificationAgent(client, **options)
    return await agent.verify_claims(Inquiry(question="Was sank?"), report, model="m")


async def test_one_pair_per_call_with_at_most_four_in_parallel():
    client, report = Client(delay=0.01), report_of(9)
    rows = await verify(client, report)
    assert client.peak == 4
    assert len(client.calls) == 9
    assert [row.claim_id for row in rows] == [f"c-{i}" for i in range(9)]
    assert {row.quote for row in rows} == {"Costs fell by 12 percent."}
    assert {row.verifier_version for row in rows} == {PROMPT_VERSION}
    options = client.calls[0][1]
    assert options["max_tokens"] == 700
    assert options["reasoning"] == {"effort": "none"}
    # Identifiers stay local, so the model cannot invent or swap them.
    assert "ev-0" not in str(options["payload"])
    assert "c-0" not in str(options["payload"])
    summary = summarize_claim_verifications(report, rows)
    assert summary.supported_claim_count == 9
    assert summary.not_checked_claim_count == 0


@pytest.mark.parametrize(
    "first",
    [invalid(), answer(first=0), answer(first=4), answer(first=3, last=2), answer(first=99)],
)
async def test_unusable_answer_gets_one_attempt_with_reasoning(first):
    client = Client({0: [first, answer("insufficient")]})
    [row] = await verify(client, report_of(1))
    assert row.verdict is ClaimVerificationVerdict.INSUFFICIENT
    assert row.limitations == ["The evidence covers a different group, place or scope."]
    assert [call["max_tokens"] for _, call in client.calls] == [700, 4000]
    assert client.calls[1][1]["reasoning"]["effort"] == "low"


async def test_selection_of_more_than_three_sentences_is_rejected():
    text = "One is here. Two is here. Three is here. Four is here."
    client = Client({0: [answer(first=1, last=4), answer(first=1, last=3)]})
    [row] = await verify(client, report_of(1, text=text))
    assert row.quote == "One is here. Two is here. Three is here."


@pytest.mark.parametrize("verdict", ["supports", "contradicts", "insufficient", "unverifiable"])
async def test_two_unbound_answers_leave_the_pair_unchecked(verdict):
    client, report = Client({1: answer(verdict, first=9)}), report_of(3)
    rows = await verify(client, report)
    assert isinstance(rows, PartialClaimVerifications)
    assert rows.failure_code is FailureCode.MODEL_OUTPUT_INVALID
    assert [row.claim_id for row in rows] == ["c-0", "c-2"]
    assert sum(number == 1 for number, _ in client.calls) == 2
    outcome = claim_outcomes(report, rows)["c-1"]
    assert outcome.verdict is None
    assert outcome.unchecked_ids == ("ev-1",)
    assert summarize_claim_verifications(report, rows).not_checked_claim_count == 1


async def test_timeout_and_server_error_repeat_the_same_setting_once():
    client = Client(
        {
            0: ["hang", answer()],
            1: [failure(FailureCode.PROVIDER_UNAVAILABLE, status=503, retryable=True), answer()],
            2: "hang",
        }
    )
    rows = await verify(client, report_of(4), timeout_seconds=0.05)
    assert [row.claim_id for row in rows] == ["c-0", "c-1", "c-3"]
    assert rows.failure_code is FailureCode.PROVIDER_UNAVAILABLE
    assert {call["max_tokens"] for _, call in client.calls} == {700}
    assert [sum(n == i for n, _ in client.calls) for i in range(4)] == [2, 2, 2, 1]
    assert client.active == 0


async def test_rejected_request_is_not_repeated_and_stays_isolated():
    client = Client({0: failure(FailureCode.PROVIDER_UNAVAILABLE, status=400)})
    rows = await verify(client, report_of(6))
    assert len(rows) == 5
    assert len(client.calls) == 6


@pytest.mark.parametrize(
    "refusal",
    [
        failure(FailureCode.RATE_LIMITED, status=429, retryable=True),
        failure(FailureCode.PROVIDER_UNAVAILABLE, status=401),
        failure(FailureCode.PROVIDER_UNAVAILABLE, status=402),
    ],
)
async def test_refused_account_starts_no_new_pairs_and_keeps_running_ones(refusal):
    client, report = Client({0: refusal}), report_of(12)
    rows = await verify(client, report)
    # Three siblings were already running. They finish, nothing else starts.
    assert sorted(number for number, _ in client.calls) == [0, 1, 2, 3]
    assert [row.claim_id for row in rows] == ["c-1", "c-2", "c-3"]
    assert rows.failure_code is refusal.code
    assert summarize_claim_verifications(report, rows).not_checked_claim_count == 9


async def test_failure_of_every_pair_is_raised():
    with pytest.raises(ResearchFailure) as caught:
        await verify(Client({0: invalid(), 1: invalid()}), report_of(2))
    assert caught.value.code is FailureCode.MODEL_OUTPUT_INVALID


async def test_cancellation_stops_all_open_calls():
    client = Client(delay=30)
    task = asyncio.create_task(verify(client, report_of(8)))
    while client.active < 4:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.active == client.finished == 0
    assert len(client.calls) == 4


async def test_quote_missing_from_the_record_never_reaches_the_model():
    client, report = Client(), report_of(2)
    report.claims[0].quotes = {"ev-0": "Costs fell by 90 percent."}
    rows = await verify(client, report)
    assert [number for number, _ in client.calls] == [1]
    assert [row.claim_id for row in rows] == ["c-1"]
    assert rows.failure_code is FailureCode.MODEL_OUTPUT_INVALID


async def test_bound_quote_selects_the_passage_in_a_long_record():
    text = "Filler text stands here. " * 300 + "Quality rose in Bonn. " + "More filler follows. " * 300
    client, report = Client(), report_of(1, text=text)
    report.claims[0].quotes = {"ev-0": "Quality rose in Bonn."}
    await verify(client, report)
    sentences = client.calls[0][1]["payload"]["sentences"]
    assert "Quality rose in Bonn." in sentences.values()
    assert len(sentences) == 12


async def test_pair_limit_checks_each_claim_once_in_claim_order():
    report = report_of(3)
    for claim in report.claims:
        claim.evidence_ids = ["ev-0", "ev-1", "ev-unknown", "ev-0"]
    client = Client()
    rows = await verify(client, report, max_pairs=4)
    assert [number for number, _ in client.calls] == [0, 1, 2, 0]
    assert [(row.claim_id, row.evidence_id) for row in rows] == [
        ("c-0", "ev-0"),
        ("c-0", "ev-1"),
        ("c-1", "ev-0"),
        ("c-2", "ev-0"),
    ]


async def test_support_with_a_gap_or_another_unit_confirms_nothing():
    report = report_of(2)
    report.evidence[1].excerpt = TEXT.replace("percent", "percentage points")
    rows = await verify(Client({0: answer(gap="time")}), report)
    assert [row.verdict for row in rows] == [ClaimVerificationVerdict.INSUFFICIENT] * 2
    assert all(row.limitations for row in rows)


async def test_no_cited_record_needs_no_call():
    report = report_of(1)
    report.claims[0].evidence_ids = ["ev-unknown"]
    client = Client()
    assert await verify(client, report) == []
    assert not client.calls


async def test_shared_client_rejects_a_truncated_answer_and_passes_settings_on():
    requests = []

    class Message:
        usage_metadata = {"input_tokens": 10, "output_tokens": 700, "total_tokens": 710}

        def __init__(self, reason):
            self.response_metadata = {"finish_reason": reason, "cost": 0.001}

    class Chat:
        def with_structured_output(self, schema, **options):
            requests.append(options["reasoning"])
            return self

        async def ainvoke(self, messages):
            # The truncated answer is parseable and would confirm the claim.
            done = len(requests) > 1
            return {
                "parsed": (answer("insufficient") if done else answer()).model_dump(),
                "raw": Message("stop" if done else "length"),
            }

    limits = []
    client = OpenRouterClient(
        "test-key", chat_model_factory=lambda model, tokens: limits.append(tokens) or Chat()
    )
    agent = ClaimVerificationAgent(client)
    inquiry = Inquiry(question="Was sank?")
    [row] = await agent.verify_claims(inquiry, report_of(1), model="deepseek-v4-flash")
    assert row.verdict is ClaimVerificationVerdict.INSUFFICIENT
    assert requests == [dict(WITHOUT_REASONING.reasoning), dict(WITH_REASONING.reasoning)]
    assert limits == [700, 4000]
    assert client.drain_usage(inquiry.id).model_calls == 2


@pytest.mark.parametrize("status", [429, 401])
async def test_shared_client_errors_stop_new_pairs(status):
    calls = []

    class ProviderError(Exception):
        status_code = status

    class Chat:
        def with_structured_output(self, schema, **options):
            return self

        async def ainvoke(self, messages):
            calls.append(1)
            await asyncio.sleep(0)
            raise ProviderError("private provider text")

    client = OpenRouterClient(
        "test-key", max_retries=0, chat_model_factory=lambda model, tokens: Chat()
    )
    with pytest.raises(ResearchFailure) as caught:
        await ClaimVerificationAgent(client).verify_claims(
            Inquiry(question="Was sank?"), report_of(10), model="deepseek-v4-flash"
        )
    assert len(calls) == 4
    assert "private" not in str(caught.value)


VERDICTS = ClaimVerificationVerdict


def test_every_combination_follows_the_first_matching_rule() -> None:
    counts = dict.fromkeys(VERDICTS, 0)
    for subject, period, conflict, gap in product(Subject, Period, Conflict, EvidenceGap):
        row = answer(subject=subject, period=period, conflict=conflict, gap=gap)
        verdict = derive_verdict(row)
        counts[verdict] += 1
        same = subject is Subject.SAME and period is not Period.DIFFERENT
        if gap is EvidenceGap.PREDICTION:
            assert verdict is VERDICTS.UNVERIFIABLE
        elif conflict is not Conflict.NONE and same:
            assert verdict is VERDICTS.CONTRADICTS
        elif conflict is Conflict.NONE and gap is EvidenceGap.NONE and same:
            assert verdict is VERDICTS.SUPPORTS
        else:
            assert verdict is VERDICTS.INSUFFICIENT
    # Only two of 360 answers confirm a claim: the period is covered or not named.
    assert sum(counts.values()) == 360
    assert counts[VERDICTS.SUPPORTS] == 2


async def test_every_open_verdict_explains_itself_to_the_repair_step() -> None:
    report = report_of(1)
    for subject, period, conflict, gap in product(Subject, Period, Conflict, EvidenceGap):
        row = answer(subject=subject, period=period, conflict=conflict, gap=gap)
        [found] = await verify(Client({0: row}), report)
        open_verdict = found.verdict in {VERDICTS.INSUFFICIENT, VERDICTS.UNVERIFIABLE}
        assert bool(found.limitations) is open_verdict
        assert len(found.limitations) == len(set(found.limitations))


@pytest.mark.parametrize(
    ("first", "count", "expected"),
    [
        (1, 1, Binding.EXACT),
        (2, 2, Binding.EXACT),
        (4, 1, Binding.EXACT),
        (4, 3, Binding.CLAMPED),
        (0, 1, Binding.UNKNOWN_SENTENCE),
        (5, 1, Binding.UNKNOWN_SENTENCE),
        (1, 0, Binding.INVALID_COUNT),
        (1, 4, Binding.INVALID_COUNT),
        (2, 3, Binding.OMITTED_TEXT),
    ],
)
def test_binding_names_the_reason_of_a_rejection(first, count, expected) -> None:
    sentences = ["One.", "Two.", "Three.", "[…] Four."]
    if expected is not Binding.OMITTED_TEXT:
        sentences[3] = "Four."
    row = answer(first_sentence=first, sentence_count=count)
    assert check_binding(row, sentences) is expected


async def test_quote_ends_at_the_last_sentence_when_the_count_is_too_high() -> None:
    [row] = await verify(Client({0: answer(first=3, last=5)}), report_of(1))
    assert row.quote == "Quality was not measured."


async def test_request_offers_only_existing_sentences_and_no_verdict() -> None:
    bodies = []

    def handle(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(503, json={"error": {"message": "busy", "code": 503}})

    client = OpenRouterClient("test-key", max_retries=0)
    build = client._build_chat_model

    def local(model_id, tokens):
        chat = build(model_id, tokens)
        chat.client.sdk_configuration.async_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handle)
        )
        return chat

    client._chat_model_factory = local
    with pytest.raises(ResearchFailure):
        await ClaimVerificationAgent(client).verify_claims(
            Inquiry(question="Was sank?"), report_of(1), model="deepseek-v4-flash"
        )
    # One request per attempt shows that nothing repeats a server error in between.
    assert len(bodies) == 2
    schema = bodies[0]["response_format"]["json_schema"]
    fields = schema["schema"]["properties"]
    assert schema["strict"] is True
    assert list(fields) == [
        "first_sentence",
        "sentence_count",
        "subject",
        "period",
        "conflict",
        "gap",
    ]
    assert fields["first_sentence"]["enum"] == [1, 2, 3]
    assert fields["sentence_count"]["enum"] == [1, 2, 3]
    assert schema["schema"]["additionalProperties"] is False
