"""Stage 3 hybrid retrieval. Heavy model dependencies are loaded on demand."""

from .pipeline import HybridRetriever, reciprocal_rank_fusion

__all__ = ["HybridRetriever", "reciprocal_rank_fusion"]
