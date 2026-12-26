## ADDED Requirements

### Requirement: Superadmins manage external MCP servers in the panel
The admin panel SHALL let superadmins list, view, create, change and
deactivate external MCP servers (servers without an organization). No other
role SHALL see or change them, and organization-owned servers SHALL NOT be
shown.

#### Scenario: Superadmin creates an external server
- **WHEN** a superadmin adds a server with a valid name, URL, transport and
  secret
- **THEN** it is stored as an external server owned by that superadmin and
  the secret is stored encrypted

#### Scenario: Other roles are refused
- **WHEN** an admin or staff user lists, opens or changes MCP servers
- **THEN** they see no rows and writes answer 403

#### Scenario: Organization servers are hidden
- **WHEN** a superadmin lists MCP servers
- **THEN** servers owned by an organization are not listed

### Requirement: MCP server secrets are write-only in the panel
The panel SHALL never return a secret, a `secret_args` value or the
encrypted token, in lists, details or error messages. It SHALL show only
whether a secret is set and the names of the secret arguments. A secret or
`secret_args` given on change SHALL replace the stored one; leaving the
input empty SHALL keep it.

#### Scenario: Reading a server with secrets
- **WHEN** a superadmin opens a server that has a secret and secret_args
- **THEN** the response has `has_secret` true and the argument names, and
  contains no secret value or token

#### Scenario: Replacing a secret
- **WHEN** a superadmin changes a server and supplies a new secret
- **THEN** the stored credentials are replaced and the old secret no longer
  decrypts from the row

#### Scenario: Invalid input
- **WHEN** a create or change is rejected
- **THEN** the error names the offending field and never echoes a value
