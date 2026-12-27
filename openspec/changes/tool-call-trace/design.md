# Design

## Storage
`experiment_tool_calls` (model `ExperimentToolCall` in
`components/experiments/models.py`):

| column | type | notes |
| --- | --- | --- |
| `id` | uuid PK | |
| `result_id` | uuid FK `experiment_results.id` ON DELETE CASCADE | deleting an experiment cascades through its results |
| `round` | int | 1-based tool round |
| `position` | int | 0-based order of the call within the round |
| `tool` | varchar(255) | name requested by the model (untrusted) |
| `arguments` | jsonb | sanitized arguments, or `{"truncated_preview": "..."}` |
| `arguments_truncated` | bool | |
| `output` | text | the text returned to the model, bounded |
| `output_truncated` | bool | |
| `is_error` | bool | tool error, MCP error, unknown tool or deadline |
| `latency_ms` | float | measured around the call (wall clock) |
| `created_at` | timestamptz | |

Unique index `uq_experiment_tool_calls_result_round_position` on
`(result_id, round, position)` serves every read (API by result, export by
result ids, metrics join on `result_id`) and makes a duplicated insert of
the same entry impossible. Metrics join it with `experiment_results`
filtered by `experiment_id` (existing index). Migration `0012` creates the
table only; existing rows are untouched, downgrade drops the table.

## Bounds and sanitizing (pure helpers in `experiments/utils.py`)
- `sanitize_text` (moved from the runner): drop NUL, replace lone
  surrogates with U+FFFD. PostgreSQL `text` and `jsonb` reject both.
- `bound_tool_output(text)`: sanitize and cut at
  `MAX_STORED_TOOL_OUTPUT_CHARS = 4000` (marker included) -> `(text, cut)`.
- `bound_tool_arguments(args)`: recursively sanitize keys and string
  values, encode as JSON; if the encoding exceeds
  `MAX_STORED_TOOL_ARGUMENTS_CHARS = 4000` or cannot be encoded (too deep,
  non-finite floats), store `{"truncated_preview": <first chars>}` and flag it.
- `MAX_STORED_TOOL_CALLS = 100` per result: later calls still run and
  still reach the model, but are not stored (a count is logged, no content).

## Runner
`_Progress` gets a `trace` list. `_converse` appends one entry per call
(including unknown tools and a call cut by the deadline, recorded as an
error). `run` attaches the trace to the outcome (also for the interrupted
outcome); the fallback outcome after a failed write stores no trace, since
the trace may be what the database rejected. `_persist` stores the trace
only when `write_outcome` succeeded, after deleting any previous trace of
the result, in the same transaction. `reset_failed` deletes the trace of
the results it resets.

## API
`GET /experiments/{experiment_id}/results/{result_id}/tool-calls` (limit /
offset) -> `ExperimentToolCallPageSchema`. The service checks the
experiment with the caller's scope and that the result belongs to it;
otherwise `ExperimentNotFoundError` / `ResultNotFoundError` -> 404.

## Export
`ExportRow` carries `tool_calls`, `tool_errors`, `tool_latency_ms` (null
when no calls) from one aggregate query per batch. CSV appends the three
numeric columns after `response_truncated`. JSON always carries the three
values; with responses it adds `tool_trace`, loaded per chunk of 20 results
in its own short session so memory stays bounded (at most 20 x 100 bounded
entries).

## Metrics
`TargetComparisonSchema.tools: ToolUsageSchema` with `calls`, `errors`,
`error_rate`, `results_with_calls` and `latency: LatencyStatsSchema`,
computed in SQL per `(provider, model)` over all trace rows of the
experiment (whatever the result status, since failed results also called
tools).

## Limitations
The stored output is a prefix of what the model received (which is itself
bounded at 20 000 characters). The trace is a record of the last run only.
