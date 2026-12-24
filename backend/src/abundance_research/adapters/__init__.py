"""Infrastructure adapters for external model and evidence providers."""

from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    PassageHit,
)
from abundance_research.adapters.models import ModelCatalog, OpenRouterResearchModel
from abundance_research.adapters.tavily import TavilyEvidenceSource

__all__ = [
    "LocalCorpusEvidenceSource",
    "ModelCatalog",
    "OpenRouterResearchModel",
    "PassageHit",
    "TavilyEvidenceSource",
]
