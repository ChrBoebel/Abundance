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
    return OpenRouterClient("test-key", chat_model_factory=lambda model, tokens: chat), chat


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
