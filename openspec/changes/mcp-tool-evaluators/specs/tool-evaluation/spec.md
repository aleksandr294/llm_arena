# Spec Delta

## ADDED Requirements

### Requirement: Expected tool calls in test cases
A test case SHALL accept an optional `expected_tool_calls` list of at most 20 entries, each with a `name` and optional `arguments` object, and SHALL return it unchanged.

#### Scenario: Stored and returned
- **WHEN** a case is created with `expected_tool_calls`
- **THEN** reading the case returns the same list

#### Scenario: Invalid entry
- **WHEN** an entry has an empty name
- **THEN** the response is 422

### Requirement: Deterministic tool-call evaluators
The system SHALL provide the evaluators `tool_called`, `tool_args_match` and `max_tool_calls`, which judge the tool calls the model made. When the calls are not recorded they SHALL return `skipped` and SHALL NOT invent a verdict. Details SHALL NOT contain tool names or argument values.

#### Scenario: Tool called
- **WHEN** `tool_called` names a tool the model called
- **THEN** the outcome is passed

#### Scenario: Tool missing
- **WHEN** the model never called the expected tool
- **THEN** the outcome is failed

#### Scenario: Arguments mismatch
- **WHEN** a call to the expected tool has a different argument value
- **THEN** `tool_args_match` fails

#### Scenario: Too many calls
- **WHEN** the model made more calls than `max_calls`
- **THEN** `max_tool_calls` fails

#### Scenario: Calls unavailable
- **WHEN** no tool calls were recorded for the result
- **THEN** the outcome is skipped with reason `tool_calls_unavailable`
