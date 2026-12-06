# Spec Delta

## ADDED Requirements

### Requirement: MCP tool listing and calling
The system SHALL connect to a remote MCP server over streamable HTTP or SSE, list its tools and call a tool by name, returning normalized schemas.

#### Scenario: List tools
- **WHEN** the server advertises tools
- **THEN** each is returned as a McpToolSchema with name, description and input schema

#### Scenario: Call tool
- **WHEN** a tool call succeeds
- **THEN** a McpToolResultSchema with the text content is returned

### Requirement: MCP authentication headers
The system SHALL build request headers from an auth type, params and a secret, and SHALL NOT expose the secret in errors.

#### Scenario: Bearer
- **WHEN** the auth type is bearer
- **THEN** an Authorization Bearer header is produced

#### Scenario: Missing secret
- **WHEN** a secret is required but absent
- **THEN** an auth error is raised

### Requirement: Normalized MCP errors
The system SHALL convert failures into McpConnectionError, McpAuthError, McpTimeoutError or McpToolError, each carrying a normalized kind.

#### Scenario: Timeout
- **WHEN** the server does not answer within the configured timeout
- **THEN** McpTimeoutError with kind timeout is raised

#### Scenario: Auth rejected
- **WHEN** the server answers 401 or 403
- **THEN** McpAuthError with kind auth is raised

#### Scenario: Malformed response
- **WHEN** the server returns an unusable payload
- **THEN** an error with kind malformed_response is raised

#### Scenario: Tool failure
- **WHEN** a tool result is flagged as an error
- **THEN** McpToolError with kind tool is raised
