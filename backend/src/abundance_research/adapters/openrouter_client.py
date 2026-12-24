"""Shared OpenRouter client for all schema-constrained research roles."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Callable, Mapping
from itertools import count
from typing import Any, NoReturn, TypeVar

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.function_calling import convert_to_json_schema
from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel, SecretStr, ValidationError

from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.observability import ArtifactKind, ArtifactRevision, ModelUsage

StructuredOutput = TypeVar("StructuredOutput", bound=BaseModel)
ChatModelFactory = Callable[[str, int], Any]


class ModelCatalog:
    """Allow only reviewed model aliases exposed by the product."""

    DEFAULT_ALIAS = "deepseek-v4.1-flash-1214"
    # OpenRouter model and endpoint catalog checked 2026-12-23. Keep the
    # evaluated verification revision independent of the research default.
    _MODELS = {
        DEFAULT_ALIAS: "deepseek/deepseek-v4.1-flash-1214",
        "gemini-3.8-flash": "google/gemini-3.8-flash",
        "gpt-6.1-terra": "openai/gpt-6.1-terra",
        "claude-sonnet-5.6": "anthropic/claude-sonnet-5.6",
        "glm-5.3-free": "z-ai/glm-5.3:free",
        "deepseek-v4-flash": "deepseek/deepseek-v4-flash-0731",
        "gemini": "google/gemini-2.5-flash-lite",
        "deepseek": "deepseek/deepseek-v3.2",
    }

    @classmethod
    def resolve(cls, alias: str) -> str:
        """Resolve a public alias without accepting arbitrary provider model IDs."""
        model = cls._MODELS.get(alias)
        if model is None:
            raise ResearchFailure(
                FailureCode.INVALID_INPUT,
                "Das ausgewählte Modell wird nicht unterstützt.",
            )
        return model

    @classmethod
    def artifact(cls, alias: str) -> ArtifactRevision:
        """Record which provider model an alias stood for during a run."""
        try:
            version = cls.resolve(alias)
        except ResearchFailure:
            version = "unresolved"
        return ArtifactRevision(kind=ArtifactKind.MODEL, name=alias, version=version)

    @classmethod
    def aliases(cls) -> tuple[str, ...]:
        """Return stable model aliases in display order."""
        return tuple(cls._MODELS)


def _strict_schema(output_type: type[BaseModel]) -> dict[str, Any]:
    """Close nested objects and leave unsupported constraints to local validation."""
    schema = convert_to_json_schema(output_type, strict=True)

    def simplify(node: dict[str, Any]) -> None:
        node.pop("default", None)
        for key in ("minLength", "maxLength", "minItems", "maxItems"):
            if key in node:
                hint = f"{key}={node.pop(key)}"
                node["description"] = f"{node.get('description', '')} {hint}".strip()
        for child in node.get("properties", {}).values():
            simplify(child)
        if "items" in node:
            simplify(node["items"])
        for child in node.get("anyOf", []):
            simplify(child)

    simplify(schema)
    return schema


def _was_refused(exc: Exception) -> bool:
    """Tell whether the provider turned a request away before answering it.

    A timeout while waiting for the answer does not count. That request may
    still be running and charged, so a repetition could pay for it twice.
    """
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status == 429 or status >= 500
    return isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)


class OpenRouterClient:
    """Send bounded requests and account for them. It holds no prompts or tools."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        timeout_seconds: float = 90.0,
        max_retries: int = 2,
        retry_delay_seconds: float = 1.0,
        chat_model_factory: ChatModelFactory | None = None,
    ) -> None:
        """Initialize provider configuration without exposing credentials."""
        if not api_key:
            raise ResearchFailure(
                FailureCode.CONFIGURATION,
                "Der Modellanbieter ist nicht konfiguriert.",
            )
        self._api_key = SecretStr(api_key)
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._retry_delay_seconds = retry_delay_seconds
        self._chat_model_factory = chat_model_factory or self._build_chat_model
        self._usage: dict[str, ModelUsage] = {}

    def _build_chat_model(self, model_id: str, max_tokens: int) -> ChatOpenRouter:
        """Build the official LangChain OpenRouter integration without tools."""
        is_default = model_id == ModelCatalog.resolve(ModelCatalog.DEFAULT_ALIAS)
        chat_model = ChatOpenRouter(
            model=model_id,
            api_key=self._api_key,
            base_url=self._base_url,
            # GPT-6.1 and Sonnet 5.6 have no temperature parameter. Requiring
            # one would exclude every compatible OpenRouter endpoint.
            temperature=None if model_id.startswith(("openai/", "anthropic/")) else 0,
            max_tokens=max_tokens,
            timeout=int(self._timeout_seconds * 1000),
            max_retries=0,
            openrouter_provider={
                "require_parameters": True,
                "sort": "price" if is_default else "throughput",
            },
        )
        # The SDK retries for a period of time and reports only the last answer.
        # Zero merely omits the setting, which selects the SDK's own default.
        # This client counts its retries instead, so that call limits hold.
        chat_model.client.sdk_configuration.retry_config = None
        return chat_model

    async def complete(
        self,
        output_type: type[StructuredOutput],
        *,
        model_alias: str,
        max_tokens: int,
        system: str,
        payload: dict[str, Any],
        usage_key: str,
        reasoning: dict[str, Any] | None = None,
        closed_schema: bool = False,
    ) -> StructuredOutput:
        """Request one schema-constrained completion without tool capabilities.

        `reasoning` is passed on unchanged. Without it the adapter requests low
        effort, except for older models that keep their provider default.
        A provider error stays available as `__cause__` of the failure.
        """
        try:
            model_id = ModelCatalog.resolve(model_alias)
            chat_model = self._chat_model_factory(model_id, max_tokens)
            structured_options: dict[str, Any] = {}
            if reasoning is not None:
                structured_options["reasoning"] = reasoning
            elif model_alias not in {"deepseek-v4-flash", "gemini", "deepseek"}:
                # Reasoning counts against max_tokens. Keep the existing output
                # budgets usable even for models that default to high or max.
                structured_options["reasoning"] = {"effort": "low", "exclude": True}
            structured_model = chat_model.with_structured_output(
                _strict_schema(output_type)
                if closed_schema or model_id.startswith(("openai/", "anthropic/"))
                else output_type,
                method="json_schema",
                strict=True,
                include_raw=True,
                **structured_options,
            )
            messages = [
                SystemMessage(content=system),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ]
            for attempt in count():
                raw = None
                try:
                    response = await structured_model.ainvoke(messages)
                    if isinstance(response, dict):
                        raw = response.get("raw")
                    break
                except Exception as exc:
                    if attempt >= self._max_retries or not _was_refused(exc):
                        raise
                finally:
                    # A timeout or cancelled invocation has unknown charges. It
                    # must not disappear behind the successful calls in a run.
                    self._record_usage(usage_key, raw)
                await asyncio.sleep(self._retry_delay_seconds * 2**attempt)
            if isinstance(response, dict) and "parsed" in response:
                parsed = response["parsed"]
                # The LangChain JSON parser can close a truncated object. A
                # parseable prefix can omit claims or whole opposing sources.
                metadata = getattr(raw, "response_metadata", None) or {}
                if parsed is None or metadata.get("finish_reason") == "length":
                    parsing_error = response.get("parsing_error")
                    raise ResearchFailure(
                        FailureCode.MODEL_OUTPUT_INVALID,
                        "Die Modellantwort entsprach nicht dem erwarteten Format.",
                        retryable=False,
                        cause=(
                            parsing_error
                            if isinstance(parsing_error, Exception)
                            else None
                        ),
                    )
            else:
                parsed = response
            try:
                return output_type.model_validate(parsed)
            except ValidationError as exc:
                raise ResearchFailure(
                    FailureCode.MODEL_OUTPUT_INVALID,
                    "Die Modellantwort entsprach nicht dem erwarteten Format.",
                    cause=exc,
                ) from exc
        except ResearchFailure:
            raise
        except Exception as exc:
            self._raise_provider_failure(exc)

    def _record_usage(self, usage_key: str, raw_message: Any) -> None:
        """Aggregate token and cost metadata without retaining message content."""
        raw_usage = getattr(raw_message, "usage_metadata", None) or {}
        response_metadata = getattr(raw_message, "response_metadata", None) or {}
        # ChatOpenRouter surfaces usage.cost directly on the message.
        cost = response_metadata.get("cost")
        if cost is None:
            nested = response_metadata.get("token_usage")
            cost = nested.get("cost") if isinstance(nested, Mapping) else None
        price = (
            float(cost)
            if isinstance(cost, int | float)
            and not isinstance(cost, bool)
            and math.isfinite(cost)
            and cost >= 0
            else None
        )
        usage = ModelUsage(
            input_tokens=int(raw_usage.get("input_tokens", 0) or 0),
            output_tokens=int(raw_usage.get("output_tokens", 0) or 0),
            total_tokens=int(raw_usage.get("total_tokens", 0) or 0),
            model_calls=1,
            priced_calls=int(price is not None),
            cost_usd=price,
        )
        current = self._usage.get(usage_key, ModelUsage())
        self._usage[usage_key] = current.add(usage)

    def peek_usage(self, usage_key: str) -> ModelUsage:
        """Return the usage so far, for example to stop optional work in time."""
        return self._usage.get(usage_key, ModelUsage())

    def drain_usage(self, usage_key: str) -> ModelUsage:
        """Return and clear usage for a completed run."""
        return self._usage.pop(usage_key, ModelUsage())

    @staticmethod
    def _raise_provider_failure(exc: Exception) -> NoReturn:
        status = getattr(exc, "status_code", None)
        if status == 429:
            raise ResearchFailure(
                FailureCode.RATE_LIMITED,
                "Der Modellanbieter ist vorübergehend ausgelastet.",
                retryable=True,
                cause=exc,
            ) from exc
        raise ResearchFailure(
            FailureCode.PROVIDER_UNAVAILABLE,
            "Der Modellanbieter konnte die Recherche nicht fortsetzen.",
            retryable=status is None or (isinstance(status, int) and status >= 500),
            cause=exc,
        ) from exc
