# Spec Delta

## ADDED Requirements

### Requirement: MCP servers in experiment config
The system SHALL accept `mcp_servers` with a non-empty `allowed_tools` allowlist per server and `max_tool_rounds` in the experiment config.

#### Scenario: Missing allowlist
- **WHEN** a server has an empty allowlist
- **THEN** validation fails

#### Scenario: Unknown tool
- **WHEN** an allowed tool is not offered by the server
- **THEN** creation is rejected with 422

### Requirement: Access to servers
The system SHALL reject servers that are inactive or belong to another organization.

#### Scenario: Foreign server
- **WHEN** the server belongs to another organization
- **THEN** creation is rejected as if the server did not exist

### Requirement: Tool snapshot
The system SHALL freeze name, description, input schema and hash of each allowed tool in the experiment config, without secrets or URLs.

#### Scenario: Snapshot stored
- **WHEN** an experiment is created with an allowlist
- **THEN** its config holds the snapshot of exactly the allowed tools
