# Design

The runner's private semaphore dict moves into `ProviderLimiter`. The runner
still defaults to its own limiter from `max_concurrency` when none is
injected; `EvaluationService` without a limiter stays unbounded (admin/API
paths that never call the judge). The shared instance is cached per limit in
`build_provider_limiter` and passed in by `get_runner()` and
`get_evaluation_service()`. The runner holds a slot only during generation
and evaluation is enqueued after release, so no nested slot can deadlock.
