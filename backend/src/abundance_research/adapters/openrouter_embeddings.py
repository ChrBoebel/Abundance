"""Embed search questions, and explicitly chosen notes, through OpenRouter."""

from __future__ import annotations

import json
import logging
import math
import unicodedata
from collections import OrderedDict
from hashlib import sha256
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import numpy as np

from abundance_research.adapters.passage_vectors import (
    REFERENCE_KEY,
    EmbeddingError,
    VectorSpace,
)
from abundance_research.observability import ModelUsage

logger = logging.getLogger(__name__)

BASE_URL = "https://openrouter.ai/api/v1"
MODEL = "intfloat/multilingual-e5-large"
# Input price checked on 2026-12-24. A request that costs more than its upper
# bound at this price stops all further requests.
USD_PER_TOKEN = 1e-8
SPACE = VectorSpace(
    version=f"openrouter-{MODEL.replace('/', '-')}-1024-{REFERENCE_KEY}-v1",
    dimensions=1024,
    # Taken over from the small local model. Not yet calibrated for this one.
    min_lead=0.10,
    batch=8,
)
# Ignore a price that only exceeds the bound because of a minimum charge.
_ROUNDING_USD = 1e-5
_MAX_RESPONSE_BYTES = 4_000_000
_REMEMBERED_QUESTIONS = 256
CONTEXT_TOKENS = 512
# With the prefix and three special tokens, this many characters always fit.
# The research graph limits its questions to the same length.
QUESTION_CHARS = 500


class _NoRedirect(HTTPRedirectHandler):
    """Never forward the key or a question to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _prefixed(text: str, query: bool) -> str:
    return ("query: " if query else "passage: ") + text


def shorten_question(question: str) -> str:
    """Keep the start of a question so that the model accepts it for certain."""
    # The tokenizer applies NFKC, which can lengthen a text, so do it first.
    readable = question.encode("utf-8", "replace").decode()
    text = " ".join(unicodedata.normalize("NFKC", readable).split())
    if len(text) <= QUESTION_CHARS:
        return text
    logger.info("Question shortened for vector search")
    cut = text[: QUESTION_CHARS + 1].rfind(" ")
    return text[: cut if cut > 0 else QUESTION_CHARS]


def cost_bound(text: str, *, query: bool = False) -> float:
    """Bound the reviewed price, as every token covers at least one character."""
    length = len(unicodedata.normalize("NFKC", _prefixed(text, query)))
    # Allow for the start, end and word boundary tokens.
    return (length + 3) * USD_PER_TOKEN


def _digest(question: str) -> bytes:
    return sha256(question.encode()).digest()


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


class OpenRouterEncoder:
    """Send texts in one request and account for the cost. Not safe for parallel use."""

    space = SPACE

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = BASE_URL,
        timeout_seconds: float = 10.0,
        max_cost_usd: float | None = None,
    ) -> None:
        """Validate the connection settings without contacting the service."""
        parts = urlsplit(base_url)
        loopback = parts.hostname in {"127.0.0.1", "localhost"}
        if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
            raise EmbeddingError("OpenRouter embeddings require an HTTPS address")
        if not api_key or not api_key.isascii() or not api_key.isprintable():
            raise EmbeddingError("OPENROUTER_API_KEY is missing or malformed")
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/embeddings"
        self._timeout = timeout_seconds
        self._max_cost = max_cost_usd
        self._spent = 0.0
        self._usage = ModelUsage()
        self._questions: OrderedDict[bytes, np.ndarray] = OrderedDict()
        self._opener = build_opener(_NoRedirect)

    def take_usage(self) -> ModelUsage:
        """Return and clear the usage since the last call."""
        usage, self._usage = self._usage, ModelUsage()
        return usage

    def encode(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """Return unit vectors in input order and reuse those of recent questions."""
        if not query:
            return np.stack(self._embed(texts, query))
        # Remember digests only, so that no question stays readable in memory.
        questions = {_digest(text): text for text in map(shorten_question, texts)}
        order = [_digest(shorten_question(text)) for text in texts]
        missing = [key for key in questions if key not in self._questions]
        known = {key: self._questions[key] for key in questions if key in self._questions}
        if missing:
            known.update(zip(missing, self._embed([questions[key] for key in missing], query)))
        for key in order:
            self._questions[key] = known[key]
            self._questions.move_to_end(key)
        while len(self._questions) > _REMEMBERED_QUESTIONS:
            self._questions.popitem(last=False)
        return np.stack([known[key] for key in order])

    def _embed(self, texts: list[str], query: bool) -> list[np.ndarray]:
        """Send one request for all texts, without a retry."""
        bound = sum(cost_bound(text, query=query) for text in texts)
        if self._max_cost is not None and self._spent + bound > self._max_cost:
            raise EmbeddingError("The embedding cost limit is reached")
        # An interrupted request may still be charged. Count it without a price.
        usage = ModelUsage(model_calls=1)
        try:
            body = self._send([_prefixed(text, query) for text in texts])
            reported = body.get("usage")
            details = reported if isinstance(reported, dict) else {}
            tokens = int(_number(details.get("prompt_tokens")) or 0)
            cost = _number(details.get("cost"))
            usage = ModelUsage(
                input_tokens=tokens,
                total_tokens=tokens,
                model_calls=1,
                priced_calls=int(cost is not None),
                cost_usd=cost,
            )
        finally:
            self._usage = self._usage.add(usage)
            self._spent += bound if usage.cost_usd is None else usage.cost_usd
        if cost is not None and cost > max(bound, _ROUNDING_USD):
            raise EmbeddingError("OpenRouter charged more than the reviewed price")
        vectors = self._vectors(body, len(texts))
        if not query:
            self._check_context(texts, tokens)
        return vectors

    @staticmethod
    def _check_context(texts: list[str], tokens: int) -> None:
        """Reject passages that the model may have cut without saying so."""
        lengths = [len(_prefixed(text, False)) for text in texts]
        # Only the sum is reported. Assume a tenth more for the longest text.
        if tokens == 0 or 1.1 * tokens * max(lengths) / sum(lengths) > CONTEXT_TOKENS:
            raise EmbeddingError("A passage may exceed the context of the embedding model")

    def _send(self, texts: list[str]) -> dict[str, Any]:
        request = Request(
            self._url,
            data=json.dumps(
                {"model": MODEL, "input": texts, "encoding_format": "float"}
            ).encode(),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
        )
        # Provider bodies and header errors can contain the text or the key.
        # Report only the status and never retry.
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
            body = json.loads(raw) if len(raw) <= _MAX_RESPONSE_BYTES else None
        except HTTPError as exc:
            exc.close()
            raise EmbeddingError(f"OpenRouter embeddings failed (HTTP {exc.code})") from None
        except (OSError, ValueError, RecursionError) as exc:
            raise EmbeddingError(
                f"OpenRouter embeddings failed ({type(exc).__name__})"
            ) from None
        if not isinstance(body, dict):
            raise EmbeddingError("OpenRouter returned an invalid embedding response")
        return body

    @staticmethod
    def _vectors(body: dict[str, Any], count: int) -> list[np.ndarray]:
        """Restore the input order and accept only one usable vector per text."""
        try:
            if body.get("model", MODEL) != MODEL:
                raise EmbeddingError("OpenRouter answered with another embedding model")
            items = {item["index"]: item["embedding"] for item in body["data"]}
            # True and 1.0 would also pass as the index 1.
            if any(type(index) is not int for index in items):
                raise TypeError
            if len(body["data"]) != count or set(items) != set(range(count)):
                raise ValueError
            raw = [np.asarray(items[i]) for i in range(count)]
            if any(row.dtype.kind not in "if" for row in raw):
                raise TypeError
            rows = [row.astype(np.float32) for row in raw]
            norms = [float(np.linalg.norm(row)) for row in rows]
            if any(row.shape != (SPACE.dimensions,) for row in rows) or not all(
                math.isfinite(norm) and norm > 0 for norm in norms
            ):
                raise ValueError
        except EmbeddingError:
            raise
        except (KeyError, TypeError, ValueError, OverflowError):
            raise EmbeddingError(
                "OpenRouter returned an invalid embedding response"
            ) from None
        return [row / norm for row, norm in zip(rows, norms)]
