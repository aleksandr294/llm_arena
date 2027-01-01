# Tasks

- [x] 1. Model `ExperimentToolCall`, migration `0012` with the unique index, migration test.
- [x] 2. Pure sanitize/bound helpers in `experiments/utils.py` (move `sanitize_text` from the runner) with unit tests.
- [x] 3. Runner records the trace and persists it with the outcome; `reset_failed` clears it; repository methods; runner tests.
- [x] 4. API endpoint for reading one result's trace (schemas, service, router) with API tests.
- [x] 5. Export: per-row tool counts in CSV/JSON and the full trace in JSON with responses; export tests.
- [x] 6. Comparison tool metrics (calls, errors, error rate, latency); metrics tests.
- [x] 7. Hostile-input tests with `tests/security/helpers.py`; docs update; run pytest, ruff, black, mypy.
