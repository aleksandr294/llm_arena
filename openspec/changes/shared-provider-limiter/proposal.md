# Proposal

## Why

Judge calls made by `EvaluationService` have no concurrency bound of their
own and use an `LLMService` separate from the runner's per-provider
semaphores. A burst of judge requests causes provider 429s that fail
experiment generations with `rate_limit`.

## What Changes

- New `ProviderLimiter` (one semaphore per provider) in
  `components/third_party/llm/limiter.py`, built by `build_provider_limiter`.
- `ExperimentRunner` and `EvaluationService` accept the same limiter; the
  Taskiq entry points inject one per-process instance sized by
  `LLM_MAX_CONCURRENCY`.
- Judge calls hold a slot per provider call (not across backoff sleeps).

## Impact

Components: experiments, evaluation, third_party/llm. No migration or
configuration change.
