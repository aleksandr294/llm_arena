"""Process-local bound on concurrent requests per provider.

Experiment generation and ``llm_judge`` evaluation call the same providers,
so they must draw on one limiter: separate limits would add up and a burst
of judge calls would rate-limit generations. The limiter is injected (see
the ``build_*`` factories); ``get_provider_limiter`` is the per-process
instance wired at entry points.
"""

import asyncio
from functools import lru_cache

from components.core.config import get_settings


class ProviderLimiter:
    def __init__(self, max_concurrency: int) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self._max_concurrency = max_concurrency
        self._semaphores: dict[str, asyncio.Semaphore] = {}

    def slot(self, provider: str) -> asyncio.Semaphore:
        """Async context manager holding one request slot of ``provider``."""
        semaphore = self._semaphores.get(provider)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[provider] = semaphore
        return semaphore


@lru_cache
def get_provider_limiter() -> ProviderLimiter:
    return ProviderLimiter(get_settings().llm_max_concurrency)
