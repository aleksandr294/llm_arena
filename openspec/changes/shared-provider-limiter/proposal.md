# Proposal: shared per-provider limiter

## Why
`llm_judge` calls in `EvaluationService` bypass `LLM_MAX_CONCURRENCY`: only the experiment runner has per-provider semaphores. A burst of judge requests causes provider 429s that fail experiment generations with `rate_limit`.

## What changes
- New `ProviderLimiter` (`components/third_party/llm/limiter.py`), one bounded slot pool per provider.
- `ExperimentRunner` and `EvaluationService` receive the same instance through constructors/`build_*`; the task modules wire `get_provider_limiter()`.
- Judge requests hold a slot only while the provider call runs, not during retry backoff.
