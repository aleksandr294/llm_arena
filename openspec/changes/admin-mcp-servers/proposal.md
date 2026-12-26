## Why

External (global) MCP servers have a service layer but no way to manage them
without the REST API. Superadmins need to register and maintain them in the
admin panel, without the panel ever showing a stored secret.

## What Changes

- Add an `McpServer` admin class to the panel, visible to superadmins only
  and limited to external servers (no organization).
- A superadmin can create an external server, change its connection fields,
  replace its secret and `secret_args`, and deactivate it.
- Secrets are write-only: the panel never returns a secret, a secret argument
  value or the encrypted token; only `has_secret` and the `secret_args_keys`.
- Panel tests for visibility, writes, and secret hygiene.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-panel`: adds management of external MCP servers.

## Impact

- `admin/mcp_servers/admin.py` (new), `admin/core.py` (scoping),
  `admin/__init__.py` (module list), `docs/admin-panel.md`, tests in
  `tests/admin/`. No migration, no new dependency.
