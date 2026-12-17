"""Wiring of the process-wide ``ProviderLimiter``."""

from functools import lru_cache

from components.core.config import get_settings
from components.third_party.llm.limiter import ProviderLimiter


@lru_cache
def get_provider_limiter() -> ProviderLimiter:
    """One limiter per process, shared by the runner and evaluation."""
    return ProviderLimiter(get_settings().llm_max_concurrency)
