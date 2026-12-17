# Tasks

- [x] 1. Add `ProviderLimiter` and `get_provider_limiter`.
- [x] 2. Use it in `ExperimentRunner` (injectable) and `EvaluationService._generate`.
- [x] 3. Wire the shared instance in both tasks modules and `build_evaluation_service`.
- [x] 4. Tests: judge concurrency bounded; limit shared with generation; providers independent.
