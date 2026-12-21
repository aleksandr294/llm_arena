# Tasks

- [x] 1. Add `ProviderLimiter` and `build_provider_limiter`.
- [x] 2. Use it in `ExperimentRunner` and `EvaluationService`; inject in both task entry points.
- [x] 3. Tests: judge concurrency bounded, limit shared with other holders, providers independent (`tests/llm/test_limiter.py`).
