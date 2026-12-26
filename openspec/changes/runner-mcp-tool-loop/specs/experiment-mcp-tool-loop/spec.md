# Spec Delta

## ADDED Requirements

### Requirement: Tool-calling loop
The runner SHALL execute the tool calls requested by the model through the experiment's MCP servers and return the results to the model until it answers without tool calls, `max_tool_rounds` is reached or the total deadline expires, holding no database session meanwhile.

#### Scenario: Tool used
- **WHEN** the model requests an allowed tool and then answers
- **THEN** the result succeeds with the final text and summed usage and latency

#### Scenario: Too many rounds
- **WHEN** the model still requests tools after `max_tool_rounds` rounds
- **THEN** the result fails with kind `tool_rounds_exceeded`

#### Scenario: Deadline
- **WHEN** the total deadline expires
- **THEN** the result fails with kind `timeout`

### Requirement: Snapshot consistency
The runner SHALL fail a result with kind `configuration` when a server's tool differs from or is missing against the frozen snapshot.

#### Scenario: Changed tool
- **WHEN** a tool's hash differs from the snapshot
- **THEN** the result fails with kind `configuration` and no model call is made

### Requirement: Tool failures are partial
A failing tool call SHALL be reported to the model as an error tool message and SHALL NOT fail the result.

#### Scenario: Tool error
- **WHEN** a tool returns an error
- **THEN** the model receives an error message and may continue

### Requirement: Isolation and cleanup
The runner SHALL bound tool calls with one semaphore per MCP server, use one MCP session per result and close it on success, failure and cancellation.

#### Scenario: Cancelled
- **WHEN** the run is cancelled during a tool call
- **THEN** the sessions are closed and the result is marked interrupted
