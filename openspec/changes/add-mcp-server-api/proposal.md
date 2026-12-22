# Proposal

## Why

MCP server definitions (stored by `add-mcp-server-model`, SSRF guard by
`mcp-url-ssrf-guard`, client by `add-mcp-client`) cannot be managed over
HTTP yet. Change A of the MCP series (card 4/12) adds the API.

## What Changes

- Endpoints under `/api/v1/mcp-servers`: create, list, get, update,
  deactivate (`DELETE`) and `POST /{id}/test`.
- Access: an organization's servers are managed by its members (staff and
  admins); external (global) servers are visible to everyone and managed
  only by superadmins. Servers outside the caller's visibility answer 404.
- Secrets are write-only: responses carry `has_secret` and
  `secret_args_keys` only. 422 answers of these routes never echo input.
- `POST /{id}/test` connects (SSRF guard, decrypted credentials, timeouts),
  lists tools and reports success or a normalized failure kind.
- Service methods taking a `Principal`, repository `list_visible`,
  `build_mcp_server_service` wiring of the test connector and DEV hosts.
- API, service and hostile-input tests.

Out of scope: use of tools in experiments, pagination, the DNS-pinned
transport inside the SDK client, other MCP cards.

## Impact

No migrations and no new configuration (uses `MCP_DEV_HTTP_HOSTS` and
`CREDENTIALS_ENCRYPTION_KEYS`).
