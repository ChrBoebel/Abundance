"""Composition root for the Abundance research application."""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from abundance_research.adapters import (
    LocalCorpusEvidenceSource,
    OpenRouterResearchModel,
    TavilyEvidenceSource,
)
from abundance_research.adapters.local_corpus import PASSAGE_CHARS
from abundance_research.adapters.openrouter_embeddings import OpenRouterEncoder
from abundance_research.adapters.passage_vectors import EmbeddingError
from abundance_research.application.contracts import EvidenceSource
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.settings import AbundanceSettings


def build_research_model(
    *,
    settings: AbundanceSettings | None = None,
    environment: Mapping[str, str] | None = None,
) -> OpenRouterResearchModel:
    """Build the reviewed model adapter independently for component evaluations."""
    runtime = settings or AbundanceSettings.from_environment(environment)
    source = environment if environment is not None else os.environ
    return OpenRouterResearchModel(
        source.get("OPENROUTER_API_KEY", ""),
        base_url=runtime.openrouter_base_url,
        planning_tokens=runtime.planning_model_max_tokens,
        assessment_tokens=runtime.assessment_model_max_tokens,
        synthesis_tokens=runtime.synthesis_model_max_tokens,
        verification_tokens=runtime.verification_model_max_tokens,
        assessment_batch_size=runtime.assessment_batch_size,
        assessment_max_evidence=runtime.assessment_max_evidence,
        assessment_excerpt_chars=runtime.assessment_excerpt_chars,
        verification_batch_size=runtime.verification_batch_size,
        verification_max_pairs=runtime.verification_max_pairs,
        verification_excerpt_chars=runtime.verification_excerpt_chars,
        verification_timeout_seconds=runtime.verification_timeout_seconds,
        verification_schema_retries=runtime.verification_schema_retries,
        timeout_seconds=runtime.provider_timeout_seconds,
        max_retries=runtime.provider_max_retries,
    )


def _sample_corpus() -> Path:
    """Find the bundled sample in a source checkout or the container workdir."""
    checkout = Path(__file__).resolve().parents[2] / "data" / "rag-sample.jsonl"
    return checkout if checkout.is_file() else Path("data/rag-sample.jsonl")


def _question_embeddings(
    settings: AbundanceSettings, environment: Mapping[str, str]
) -> OpenRouterEncoder | None:
    """Create the paid question encoder only after an explicit opt-in."""
    if settings.rag_embeddings != "openrouter":
        return None
    try:
        return OpenRouterEncoder(
            environment.get("OPENROUTER_API_KEY", ""), base_url=settings.openrouter_base_url
        )
    except EmbeddingError as exc:
        raise ResearchFailure(
            FailureCode.CONFIGURATION,
            "Die Online-Embeddings sind nicht konfiguriert.",
            cause=exc,
        ) from exc


def build_evidence_sources(
    settings: AbundanceSettings,
    environment: Mapping[str, str],
) -> list[EvidenceSource]:
    """Select evidence adapters without constructing an unused web client."""
    sources: list[EvidenceSource] = []
    if settings.retrieval_mode in {"local", "hybrid"}:
        sources.append(
            LocalCorpusEvidenceSource(
                settings.rag_corpus or _sample_corpus(),
                passage_chars=min(PASSAGE_CHARS, settings.max_evidence_excerpt_chars),
                embeddings=_question_embeddings(settings, environment),
            )
        )
    if settings.retrieval_mode in {"web", "hybrid"}:
        sources.append(
            TavilyEvidenceSource(
                environment.get("TAVILY_API_KEY"),
                timeout_seconds=settings.search_timeout_seconds,
                max_excerpt_chars=settings.max_evidence_excerpt_chars,
            )
        )
    return sources


def build_research_engine(
    *,
    settings: AbundanceSettings | None = None,
    environment: Mapping[str, str] | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> AbundanceResearchEngine:
    """Bind application ports to explicitly configured provider adapters."""
    runtime = settings or AbundanceSettings.from_environment(environment)
    source = environment if environment is not None else os.environ
    model = build_research_model(
        settings=runtime,
        environment=source,
    )
    return AbundanceResearchEngine(
        model,
        build_evidence_sources(runtime, source),
        model,
        assessor=model if runtime.evidence_assessment_mode == "shadow" else None,
        verifier=model if runtime.claim_verification_mode == "shadow" else None,
        verification_model_alias=runtime.verification_model_alias,
        checkpointer=checkpointer,
    )


@lru_cache(maxsize=1)
def get_research_engine() -> AbundanceResearchEngine:
    """Create one stateless adapter set per API process."""
    return build_research_engine()
