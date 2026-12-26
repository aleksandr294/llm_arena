# Design

- **Access in the service.** `McpServerService` gains principal-aware
  methods (`create_server`, `list_visible`, `get_visible`, `update_server`,
  `deactivate_server`, `test_connection`). The scope of a new server is the
  caller's organization; a superadmin has none, so creates an external
  server. Invisible servers raise `McpServerNotFoundError` (404, no
  existence leak); visible but unmanageable ones raise
  `McpServerAccessDeniedError` (403). Superadmins see and manage all.
- **Secrets.** `McpServerSchema` is the only response; it has no secret
  field. Validation errors (422) on these routes are redacted by an app
  handler (type, loc, msg only) because FastAPI echoes `input` otherwise.
- **URL safety.** `validate_mcp_url` runs on save (create, and update when
  the url changes → 422) and again before every test connection.
- **Test endpoint.** The service loads and decrypts credentials, releases
  the transaction (rollback of a read-only unit) and only then connects, so
  no connection is held during the slow call. Headers come from the auth
  type, `additional_args.headers` and `secret_args.headers`; `query_params`
  are appended to the URL; `timeout_seconds` bounds connect and call. The
  client is built by an injected factory (default `McpClient`). The answer
  is always 200 with `ok`, `tools` or `error_kind` plus a fixed message:
  raw exception text never reaches the response.
- **Limitation.** The SDK client does not use the DNS-pinned transport yet,
  so a rebinding window remains between validation and connection.
