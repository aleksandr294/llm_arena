# Proposal

## Why

Experiments will soon let models call tools from MCP servers (the
`mcp-tools` feature on the Kan board, cards 1–12). Every later step, from the
client and API to the tool loop in the runner, needs somewhere to store how to
reach a server: its URL, transport, authentication and extra connection
arguments. Today the platform has no place for user-supplied credentials. The
only secrets are provider keys read from the environment, so the storage and
encryption have to come first.

## What Changes

- New `mcp_servers` component with an `McpServer` model and Alembic migration.
  It holds name, URL, transport (`streamable_http`, `sse`; there is no `stdio`,
  because running a configured command on a worker is remote code execution),
  auth type, non-secret auth parameters, free-form `additional_args`,
  encrypted credentials, an active flag and timestamps.
- Two ownership scopes. A server belongs either to one organization or to no
  organization (an external server, shared platform-wide). Names are unique
  within each scope, ignoring case.
- Auth types `none`, `bearer`, `api_key_header` and `basic`. Validation is
  per type, so that each type requires exactly the parameters and secret it
  needs.
- `additional_args` is a free-form JSON object chosen by the user and stored
  in plain text. It is bounded in size and depth, rejects NUL and line
  breaks, and must not override reserved or authentication headers.
  `secret_args` has the same shape and rules but is stored encrypted.
- Secrets (the auth secret and `secret_args`) are encrypted at rest with a
  new shared credential cipher in `components/core`. The cipher uses the
  `cryptography` package (Fernet keys with rotation) and takes its keys from a
  new setting, `CREDENTIALS_ENCRYPTION_KEYS`. Without that setting, servers
  that carry secrets cannot be stored. Secrets are never logged and never
  returned. Read schemas expose only `has_secret` and the `secret_args` keys.
- Repository for create, read, list by scope, update and deactivate. There is
  no HTTP API yet: CRUD endpoints, access rules and the `test` endpoint come
  with card 4.

Out of scope: SSRF checks beyond URL syntax (card 2), the MCP client and
connecting (card 3), the HTTP API and access control (card 4), the admin panel
(card 5), and OAuth2 auth.

## Capabilities

### New Capabilities
- `mcp-server-registry`: how MCP server connection definitions are described,
  validated, scoped and stored, including encryption at rest of their
  credentials.

### Modified Capabilities
None. The new setting follows the existing settings and secret rules of
`service-runtime` without changing them.

## Impact

- New code: `components/mcp_servers/` (models, schemas, enums, exceptions,
  repository) and `components/core/crypto.py` (the credential cipher, shared
  with the compressors in card 11).
- `components/core/config.py`: the `credentials_encryption_keys` setting;
  `.env.example` and docs updated.
- Migration `0011` creates the `mcp_servers` table. Existing tables are not
  changed.
- New runtime dependency: `cryptography`. It is not installed today, even
  transitively. It is the standard audited implementation of authenticated
  encryption, and a hand-rolled scheme is not acceptable for stored
  credentials. pip-audit is run after adding it.
- Tests: persistence, schema validation, encryption round trip and key
  rotation, and hostile input for `additional_args`/`secret_args`.
