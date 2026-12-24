"""Composition root for the Abundance research application."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from abundance_research.adapters.catalog import CatalogAgent
from abundance_research.adapters.local_corpus import (
    PASSAGE_CHARS,
    LocalCorpusEvidenceSource,
    PassagesAgent,
)
from abundance_research.adapters.models import OpenRouterResearchModel
from abundance_research.adapters.openrouter_client import OpenRouterClient
from abundance_research.adapters.openrouter_embeddings import OpenRouterEncoder
from abundance_research.adapters.passage_vectors import EmbeddingError
from abundance_research.adapters.tavily import TavilyWebAgent
from abundance_research.adapters.verification import ClaimVerificationAgent
from abundance_research.application.contracts import RetrievalAgent
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.publication_notices import bundled_notices
from abundance_research.scholar import ScholarCatalog
from abundance_research.settings import AbundanceSettings


@dataclass(frozen=True, slots=True)
class ModelRoles:
    """The research and verification roles with their shared client."""

    research: OpenRouterResearchModel
    verification: ClaimVerificationAgent


def build_model_roles(
    *,
    settings: AbundanceSettings | None = None,
    environment: Mapping[str, str] | None = None,
) -> ModelRoles:
    """Build all model roles on one client, so that a run has one cost total."""
    runtime = settings or AbundanceSettings.from_environment(environment)
    source = environment if environment is not None else os.environ
    client = OpenRouterClient(
        source.get("OPENROUTER_API_KEY", ""),
        base_url=runtime.openrouter_base_url,
        timeout_seconds=runtime.provider_timeout_seconds,
        max_retries=runtime.provider_max_retries,
    )
    return ModelRoles(
        research=OpenRouterResearchModel(
            client,
            planning_tokens=runtime.planning_model_max_tokens,
            reading_tokens=runtime.reading_model_max_tokens,
            synthesis_tokens=runtime.synthesis_model_max_tokens,
        ),
        verification=ClaimVerificationAgent(
            client, timeout_seconds=runtime.verification_timeout_seconds
        ),
    )


def build_research_model(
    *,
    settings: AbundanceSettings | None = None,
    environment: Mapping[str, str] | None = None,
) -> OpenRouterResearchModel:
    """Build the reviewed research roles independently for component evaluations."""
    return build_model_roles(settings=settings, environment=environment).research


def _data_directory() -> Path:
    """Find the bundled data in a source checkout or the container workdir."""
    checkout = Path(__file__).resolve().parents[2] / "data"
    return checkout if (checkout / "rag-sample.jsonl").is_file() else Path("data")


def _sample_corpus() -> Path:
    return _data_directory() / "rag-sample.jsonl"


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


def build_passages(
    settings: AbundanceSettings,
    environment: Mapping[str, str],
    *,
    prepared_only: bool = False,
) -> PassagesAgent:
    """Combine the bundled notes with an optional larger corpus.

    Only questions about the notes may use the paid encoder. The other corpus
    keeps its local vectors and returns leads. With `prepared_only`, both need a
    stored index and never build one.
    """
    chars = min(PASSAGE_CHARS, settings.max_evidence_excerpt_chars)
    sample = _sample_corpus()
    embeddings = _question_embeddings(settings, environment)
    sources: list[LocalCorpusEvidenceSource | Callable[[], LocalCorpusEvidenceSource]] = [
        LocalCorpusEvidenceSource(
            sample, passage_chars=chars, embeddings=embeddings, prepared_only=prepared_only
        )
    ]
    corpus = settings.rag_corpus
    if corpus is not None and corpus.resolve() != sample.resolve():
        # Open it with the first search. A missing file must not stop the server.
        sources.append(
            lambda: LocalCorpusEvidenceSource(
                corpus, passage_chars=chars, prepared_only=prepared_only
            )
        )
    return PassagesAgent(sources)


def build_agents(
    settings: AbundanceSettings,
    environment: Mapping[str, str],
    *,
    catalog: ScholarCatalog | None = None,
    passages: PassagesAgent | None = None,
) -> list[RetrievalAgent]:
    """Build one agent per search track without constructing an unused web client."""
    agents: list[RetrievalAgent] = []
    if settings.retrieval_mode == "hybrid":
        agents.append(CatalogAgent(catalog or ScholarCatalog(_data_directory())))
    if settings.retrieval_mode in {"local", "hybrid"}:
        agents.append(passages or build_passages(settings, environment))
    if settings.retrieval_mode in {"web", "hybrid"}:
        agents.append(
            TavilyWebAgent(
                environment.get("TAVILY_API_KEY"),
                timeout_seconds=settings.search_timeout_seconds,
                max_excerpt_chars=settings.max_evidence_excerpt_chars,
            )
        )
    return agents


def build_research_engine(
    *,
    settings: AbundanceSettings | None = None,
    environment: Mapping[str, str] | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    catalog: ScholarCatalog | None = None,
    passages: PassagesAgent | None = None,
) -> AbundanceResearchEngine:
    """Bind application ports to explicitly configured provider adapters."""
    runtime = settings or AbundanceSettings.from_environment(environment)
    source = environment if environment is not None else os.environ
    models = build_model_roles(settings=runtime, environment=source)
    agents = build_agents(runtime, source, catalog=catalog, passages=passages)
    return AbundanceResearchEngine(
        models.research,
        agents,
        # The web agent also opens originals for works that were found locally.
        opener=next((agent for agent in agents if isinstance(agent, TavilyWebAgent)), None),
        verifier=models.verification if runtime.claim_verification_mode == "on" else None,
        verification_model_alias=runtime.verification_model_alias,
        reading_model_alias=runtime.reading_model_alias,
        notices=bundled_notices(),
        checkpointer=checkpointer,
    )


@lru_cache(maxsize=1)
def get_research_engine() -> AbundanceResearchEngine:
    """Create one stateless adapter set per API process."""
    return build_research_engine()
