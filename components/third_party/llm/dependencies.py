"""Wiring of the provider limiter shared by runner and evaluation."""

from functools import lru_cache

from components.third_party.llm.limiter import ProviderLimiter


@lru_cache
def build_provider_limiter(max_concurrency: int) -> ProviderLimiter:
    """One limiter per process and limit, so ``LLM_MAX_CONCURRENCY`` bounds
    the experiment runner and judge calls together."""
    return ProviderLimiter(max_concurrency)
