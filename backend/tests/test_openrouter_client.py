import asyncio
import json

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ValidationError

from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.rendering import public_report_payload
from abundance_research.domain import (
    Claim,
    ClaimVerdict,
    CounterEvidence,
    Lead,
    Origin,
    ResearchReport,
)


class Answer(BaseModel):
    text: str


class Chat:
    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.options: list[dict] = []

    def with_structured_output(self, schema, **options):
        self.options.append(options)
        return self

    async def ainvoke(self, messages):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def build(outcome) -> tuple[OpenRouterClient, Chat]:
    chat = Chat(outcome)
    factory = lambda model, tokens: chat  # noqa: E731
    return OpenRouterClient("test-key", max_retries=0, chat_model_factory=factory), chat


async def ask(client: OpenRouterClient, **options):
    return await client.complete(
        Answer,
        model_alias=options.pop("model_alias", ModelCatalog.DEFAULT_ALIAS),
        max_tokens=100,
        system="Test",
        payload={},
        usage_key="run",
        **options,
    )


@pytest.mark.parametrize("reasoning", [{"effort": "none"}, {"effort": "low", "exclude": True}])
async def test_explicit_reasoning_is_passed_on_unchanged(reasoning) -> None:
    client, chat = build({"text": "ok"})
    await ask(client, reasoning=reasoning, model_alias="deepseek-v4-flash")
    assert chat.options[0]["reasoning"] == reasoning


@pytest.mark.parametrize(
    "status,code,retryable",
    [
        (401, FailureCode.PROVIDER_UNAVAILABLE, False),
        (402, FailureCode.PROVIDER_UNAVAILABLE, False),
        (429, FailureCode.RATE_LIMITED, True),
        (503, FailureCode.PROVIDER_UNAVAILABLE, True),
    ],
)
async def test_provider_status_stays_available_to_the_caller(status, code, retryable) -> None:
    error = RuntimeError("private provider text")
    error.status_code = status  # type: ignore[attr-defined]
    client, _ = build(error)

    with pytest.raises(ResearchFailure) as caught:
        await ask(client)

    assert caught.value.code is code
    assert caught.value.retryable is retryable
    assert caught.value.__cause__ is error
    assert "private" not in caught.value.public_message
    # A failed call may still have been charged. It counts without a price.
    assert client.drain_usage("run").model_calls == 1


async def test_usage_can_be_read_during_a_run_without_clearing_it() -> None:
    raw = AIMessage(
        content="{}",
        usage_metadata={"input_tokens": 3, "output_tokens": 2, "total_tokens": 5},
        response_metadata={"cost": 0.01},
    )
    client, _ = build({"raw": raw, "parsed": Answer(text="ok")})
    await ask(client)

    assert client.peek_usage("run").cost_usd == 0.01
    assert client.drain_usage("run").total_tokens == 5
    assert client.peek_usage("run").model_calls == 0


def test_a_lead_cannot_carry_text() -> None:
    fields = {
        "key": "doi:10.1000/abc",
        "title": "A study",
        "origins": [Origin.CATALOG],
        "unit_id": "unit-1",
        "question": "What was measured?",
    }
    Lead(**fields)
    for name in ("text", "excerpt", "abstract", "metadata"):
        with pytest.raises(ValidationError):
            Lead(**fields, **{name: "unreleased"})


def test_public_report_contains_the_verdict_but_never_private_quotes() -> None:
    report = ResearchReport(
        inquiry_id="inq",
        title="Report",
        summary="Summary",
        claims=[
            Claim(
                id="checked",
                statement="Checked",
                quotes={"ev": "private passage"},
                verdict=ClaimVerdict.SUPPORTS,
                counter_evidence=[
                    CounterEvidence(summary="Objection", quotes={"ev": "private passage"})
                ],
            ),
            Claim(id="legacy", statement="Unchecked"),
        ],
    )
    payload = public_report_payload(report)
    assert payload["claims"][0]["verdict"] == "supports"
    assert "verdict" not in payload["claims"][1]
    assert "private passage" not in str(payload)
    assert "quotes" not in str(payload)


class Endpoint:
    """A loopback provider that answers requests with the given status codes."""

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.requests = 0

    async def __aenter__(self) -> "Endpoint":
        self.server = await asyncio.start_server(self._answer, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_) -> None:
        self.server.close()

    async def _answer(self, reader, writer) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).lower()
        length = int(head.split(b"content-length:")[1].split(b"\r\n")[0])
        await reader.readexactly(length)
        self.requests += 1
        status = self.statuses.pop(0) if self.statuses else 503
        answer = {
            "id": "1",
            "object": "chat.completion",
            "created": 1,
            "model": "test",
            "system_fingerprint": None,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": '{"text": "ok"}'},
                }
            ],
        }
        body = json.dumps(
            answer if status == 200 else {"error": {"code": status, "message": "busy"}}
        ).encode()
        writer.write(
            f"HTTP/1.1 {status} X\r\ncontent-type: application/json\r\n"
            f"content-length: {len(body)}\r\nconnection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()


@pytest.mark.parametrize("retries", [0, 2])
async def test_the_real_client_sends_no_more_requests_than_allowed(retries) -> None:
    async with Endpoint() as endpoint:
        client = OpenRouterClient(
            "test-key", base_url=endpoint.url, max_retries=retries, retry_delay_seconds=0
        )
        with pytest.raises(ResearchFailure) as caught:
            await ask(client)

    assert caught.value.code is FailureCode.PROVIDER_UNAVAILABLE
    assert endpoint.requests == retries + 1
    # Every request counts, so a repeated call cannot hide an unknown price.
    assert client.drain_usage("run").model_calls == retries + 1


async def test_the_real_client_recovers_after_a_refused_request() -> None:
    async with Endpoint(429, 200) as endpoint:
        client = OpenRouterClient(
            "test-key", base_url=endpoint.url, max_retries=2, retry_delay_seconds=0
        )
        answer = await ask(client)

    assert answer.text == "ok"
    assert endpoint.requests == client.drain_usage("run").model_calls == 2


@pytest.mark.parametrize("status", [400, 401, 402])
async def test_a_permanent_error_is_not_repeated(status) -> None:
    async with Endpoint(status) as endpoint:
        client = OpenRouterClient(
            "test-key", base_url=endpoint.url, max_retries=2, retry_delay_seconds=0
        )
        with pytest.raises(ResearchFailure):
            await ask(client)
    assert endpoint.requests == 1


async def test_an_unanswered_request_is_not_paid_for_twice() -> None:
    client, _ = build(TimeoutError())
    client._max_retries = 2  # noqa: SLF001
    with pytest.raises(ResearchFailure) as caught:
        await ask(client)
    assert caught.value.retryable
    assert client.drain_usage("run").model_calls == 1


@pytest.mark.parametrize("price", [None, False, -1.0, float("inf"), float("nan")])
async def test_partial_or_malformed_prices_do_not_hide_missing_costs(price) -> None:
    client, chat = build(None)
    for cost in (0.01, price):
        chat.outcome = {
            "parsed": {"text": "ok"},
            "raw": AIMessage(content="private", response_metadata={"cost": cost}),
        }
        await ask(client)
    usage = client.drain_usage("run")
    assert (usage.model_calls, usage.priced_calls, usage.cost_usd) == (2, 1, None)
    assert "private" not in usage.model_dump_json()


@pytest.mark.parametrize(
    "outcome",
    [
        # LangChain can close a truncated object. The prefix looks complete.
        {
            "parsed": {"text": "First observation."},
            "raw": AIMessage(content="", response_metadata={"finish_reason": "length"}),
        },
        {
            "parsed": None,
            "raw": AIMessage(content="private response"),
            "parsing_error": RuntimeError("private parser details"),
        },
        {"parsed": {"text": 5}},
    ],
)
async def test_incomplete_or_invalid_answers_are_rejected_without_a_retry(outcome) -> None:
    client, _ = build(outcome)
    with pytest.raises(ResearchFailure) as caught:
        await ask(client)
    assert caught.value.code is FailureCode.MODEL_OUTPUT_INVALID
    assert "private" not in caught.value.public_message
    assert client.drain_usage("run").model_calls == 1


def test_only_reviewed_model_releases_can_be_selected() -> None:
    assert {alias: ModelCatalog.resolve(alias) for alias in ModelCatalog.aliases()} == {
        "deepseek-v4.1-flash-1214": "deepseek/deepseek-v4.1-flash-1214",
        "gemini-3.8-flash": "google/gemini-3.8-flash",
        "gpt-6.1-terra": "openai/gpt-6.1-terra",
        "claude-sonnet-5.6": "anthropic/claude-sonnet-5.6",
        "glm-5.3-free": "z-ai/glm-5.3:free",
        "deepseek-v4-flash": "deepseek/deepseek-v4-flash-0731",
        "gemini": "google/gemini-2.5-flash-lite",
        "deepseek": "deepseek/deepseek-v3.2",
    }
    for unknown in ("mercury", "gemini-flash", "glm", "attacker/provider-model"):
        with pytest.raises(ResearchFailure) as caught:
            ModelCatalog.resolve(unknown)
        assert caught.value.code is FailureCode.INVALID_INPUT


def test_output_limit_and_timeout_reach_the_provider_client() -> None:
    chat = OpenRouterClient("test-key")._build_chat_model(  # noqa: SLF001
        "deepseek/deepseek-v4-flash-0731", 4321
    )
    assert chat.max_tokens == 4321
    assert chat.max_completion_tokens is None
    assert chat.request_timeout == 90_000
