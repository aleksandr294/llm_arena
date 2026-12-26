# Spec Delta

## ADDED Requirements

### Requirement: Tool calling in adapters
The system SHALL accept tool definitions and conversation history in an LLM request and return normalized tool calls, mapping to each provider's format inside its adapter.

#### Scenario: Model requests a tool
- **WHEN** the model answers with tool calls
- **THEN** the response carries LLMToolCallSchema entries with id, name and object arguments

#### Scenario: Unsupported model
- **WHEN** tools are supplied for a provider or model without tool calling
- **THEN** ToolCallingNotSupportedError is raised without calling the SDK

#### Scenario: Malformed tool call
- **WHEN** a tool call has no id or name, or its arguments are not a JSON object
- **THEN** an LLMProviderError of kind malformed_response is raised
