# Design

- `McpToolLister` port (`async (McpServer) -> list[McpToolSchema]`) is an optional constructor argument of `ExperimentService`; entry points wire the real one. Without it, a config naming MCP servers is rejected with 422.
- Access: the server must be active and either external (no organization) or belong to the dataset's organization; otherwise reported as unknown (422 on `config.mcp_servers`).
- Snapshot: `config.mcp_snapshot` is always computed server side (any client value is overwritten). Per tool: `name`, `description`, `input_schema`, `hash` (sha256 of canonical JSON of the first three). Per server: `server_id`, `name`, `tools` in allowlist order. No URL, headers or credentials.
- MCP failures while listing are reported as 422 with the normalized error kind only.
- No migration: config is JSONB; old rows validate with defaults.
