# Proposal

## Why

The platform will let experiments use tools exposed by MCP servers. Change A
of the MCP series (card 3/12) adds the client building block only: a
provider-neutral way to connect to a remote MCP server, list its tools and
call a tool, with normalized errors and explicit timeouts.

## What Changes

- New component `components/third_party/mcp` built on the official `mcp`
  Python SDK (new dependency `mcp`), supporting the `streamable_http` and
  `sse` transports.
- `auth.py` turns an auth type, params and a secret into HTTP headers.
- `schemas.py`: `McpToolSchema`, `McpToolResultSchema`.
- `exceptions.py`: `McpConnectionError`, `McpAuthError`, `McpTimeoutError`,
  `McpToolError` sharing a normalized `kind`.
- `service.py`: `McpService.list_tools`, `call_tool`, `aclose` with explicit
  timeouts.
- Tests on mocked responses.

Out of scope: persistence, API endpoints, experiment integration, secret
storage, the other MCP cards.

## Impact

- `pyproject.toml`: dependency `mcp`. The lock file cannot be regenerated
  offline and must be refreshed with `poetry lock` where network exists.
- No migrations, no configuration changes.
