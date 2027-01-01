# Spec Delta

## Purpose

Stores the MCP tool calls executed while generating an experiment result and
exposes them through the API, the export and the comparison metrics, so a
tool-using result can be explained and compared.

## ADDED Requirements

### Requirement: Tool calls are stored with the result
The system SHALL store one trace entry per executed tool call (round, order within the round, tool name, arguments, bounded output, error flag and measured latency) in the same transaction as the result outcome, for succeeded, failed and interrupted results.

#### Scenario: Tool-using result
- **WHEN** a result calls two tools in round 1 and then answers
- **THEN** the result has two trace entries for round 1, in call order, with their outputs and latencies

#### Scenario: Failed tool
- **WHEN** a tool call returns an error
- **THEN** its trace entry has `is_error` true and the result may still succeed

#### Scenario: Stale outcome
- **WHEN** a worker whose claim was taken over writes its outcome
- **THEN** neither the outcome nor its trace is stored

### Requirement: A re-run replaces the trace
The system SHALL keep only the trace of the run that produced the stored outcome; retrying failed results clears their trace.

#### Scenario: Retry failed
- **WHEN** a failed result with a trace is retried and succeeds
- **THEN** only the trace of the new run is stored

### Requirement: Trace content is untrusted and bounded
Tool names, arguments and outputs SHALL be stored without NUL bytes or lone surrogates, arguments and output SHALL be cut at fixed limits with an explicit truncation flag, and the number of stored calls per result SHALL be capped. Trace content SHALL never be logged.

#### Scenario: Hostile output
- **WHEN** a tool returns text with NUL bytes, control characters or markup
- **THEN** the stored output keeps the text minus NUL bytes and is returned unchanged by the API

#### Scenario: Oversized output
- **WHEN** a tool output exceeds the storage limit
- **THEN** the stored output is cut to the limit and `output_truncated` is true

#### Scenario: Oversized arguments
- **WHEN** the model sends arguments larger than the limit
- **THEN** a bounded preview is stored and `arguments_truncated` is true

### Requirement: Reading the trace
The system SHALL return the trace of one result, ordered by round and position and paged, at `GET /api/v1/experiments/{id}/results/{result_id}/tool-calls`, with the access of the experiment.

#### Scenario: Visible result
- **WHEN** a caller who can see the experiment reads a result's trace
- **THEN** the entries are returned in order with the total count

#### Scenario: Foreign or unknown result
- **WHEN** the experiment is outside the caller's scope or the result belongs to another experiment
- **THEN** the response is 404

### Requirement: Trace in the export
Every exported row SHALL carry the number of tool calls, the number of failed tool calls and the summed tool latency; the JSON export with responses SHALL also carry the full trace of each result. CSV text stays formula-neutralized.

#### Scenario: CSV row
- **WHEN** an experiment with tool calls is exported as CSV
- **THEN** each row has `tool_calls`, `tool_errors` and `tool_latency_ms`

#### Scenario: JSON with responses
- **WHEN** an experiment is exported as JSON with responses
- **THEN** each result has a `tool_trace` list with its entries in order

### Requirement: Tool metrics in the comparison
The comparison SHALL report per target the number of tool calls, the number of failed calls, the error rate (failed / calls, null without calls), the number of results that used tools and tool latency statistics, over all stored trace entries of the target.

#### Scenario: Target with tool calls
- **WHEN** a target made four tool calls of which one failed
- **THEN** its tool metrics report 4 calls, 1 error and an error rate of 0.25

#### Scenario: Target without tool calls
- **WHEN** a target made no tool calls
- **THEN** its tool metrics report 0 calls and a null error rate
