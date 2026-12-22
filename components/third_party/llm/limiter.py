"""Process-local concurrency bound shared by every caller of a provider."""

import asyncio


class ProviderLimiter:
    """One semaphore per provider. The experiment runner and the judge
    evaluator share one instance so their requests count against the same
    limit and judge bursts cannot starve generations into rate limits."""

    def __init__(self, max_concurrency: int) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self._max_concurrency = max_concurrency
        self._semaphores: dict[str, asyncio.Semaphore] = {}

    def slot(self, provider: str) -> asyncio.Semaphore:
        """Use as ``async with limiter.slot(provider):``."""
        semaphore = self._semaphores.get(provider)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[provider] = semaphore
        return semaphore
