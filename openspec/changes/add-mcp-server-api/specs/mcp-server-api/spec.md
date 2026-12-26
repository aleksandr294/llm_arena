# Spec Delta

## ADDED Requirements

### Requirement: MCP server management API
The system SHALL expose create, list, get, update and deactivate of MCP server definitions under `/api/v1/mcp-servers` to authenticated callers.

#### Scenario: Organization member manages organization servers
- **WHEN** a staff user creates, updates or deactivates a server of their organization
- **THEN** the operation succeeds and the server is visible to the organization

#### Scenario: Other organization
- **WHEN** a caller requests a server of another organization
- **THEN** the answer is 404

#### Scenario: External servers
- **WHEN** a superadmin creates a server
- **THEN** it is external, visible to every caller, and only a superadmin may change it (others get 403)

### Requirement: Write-only secrets
Responses SHALL never contain a secret or a `secret_args` value, only `has_secret` and `secret_args_keys`, and 422 answers of these routes SHALL NOT echo request input.

#### Scenario: Read after create
- **WHEN** a server is created with a secret and `secret_args`
- **THEN** responses show `has_secret` true and the `secret_args` keys only

### Requirement: Connection test
`POST /api/v1/mcp-servers/{id}/test` SHALL validate the URL, connect with the stored credentials and list tools, reporting failures as a normalized kind without raw error text.

#### Scenario: Success
- **WHEN** the server answers
- **THEN** `ok` is true and the tools are listed

#### Scenario: Blocked URL
- **WHEN** the URL fails the SSRF checks
- **THEN** `ok` is false with kind `url_rejected` and no connection is made
