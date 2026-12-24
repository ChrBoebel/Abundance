"""Infrastructure adapters for external model and evidence providers."""

from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    PassageHit,
)
from abundance_research.adapters.models import OpenRouterResearchModel
from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.adapters.tavily import TavilyWebAgent
from abundance_research.adapters.verification import ClaimVerificationAgent

__all__ = [
    "ClaimVerificationAgent",
    "LocalCorpusEvidenceSource",
    "ModelCatalog",
    "OpenRouterClient",
    "OpenRouterResearchModel",
    "PassageHit",
    "TavilyWebAgent",
]
