# Proposal: Tool-call trace storage and API (MCP 9/12)

## Why
The runner executes MCP tool calls during generation (MCP 8/12), but the
calls are not stored: a result shows only the final answer, so nobody can
see which tools the model called, with what arguments, what came back, how
long it took or how often tools failed. Without the trace a tool-using
result can neither be explained nor compared.

## What changes
- New table `experiment_tool_calls`: one row per executed tool call
  (`result_id`, `round`, `position`, `tool`, `arguments`, bounded `output`,
  `output_truncated`, `is_error`, `latency_ms`), with a migration and an
  index on `(result_id, round, position)`.
- The runner records each tool call and stores the trace in the same
  transaction as the result outcome (also for failed and interrupted
  runs). A re-run replaces the trace of the previous run.
- Untrusted text is made storable and bounded before storage: NUL bytes and
  lone surrogates are removed from the tool name, the arguments (keys and
  values) and the output; arguments and output are cut at fixed limits and
  the number of stored calls per result is capped.
- `GET /api/v1/experiments/{id}/results/{result_id}/tool-calls` returns the
  trace of one result (paged, scoped like the experiment).
- Export: every JSON and CSV row carries `tool_calls`, `tool_errors` and
  `tool_latency_ms`; the JSON export with responses also carries the full
  trace of each result.
- Comparison metrics: per target, number of tool calls, error count and
  error rate, and tool latency statistics.
- Hostile-input tests with the shared corpus in `tests/security/helpers.py`.

## Capabilities
- New: `experiment-tool-trace`.

## Impact
- `components/experiments` (model, repository, runner, service, schemas,
  utils), `components/metrics` (repository, service, schemas, export),
  `api/v1/endpoints/experiments.py`, migration `0012`, docs.
- CSV export gains three columns (appended after `response_truncated`,
  before the evaluator columns).

## Out of scope
UI / admin panel changes, LLM-as-a-judge over the trace, storing the full
untruncated tool output.
