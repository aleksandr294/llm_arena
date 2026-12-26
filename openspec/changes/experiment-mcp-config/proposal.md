# Proposal: MCP servers in the experiment config

## Why
Experiments must be able to use MCP tools reproducibly. The tool definitions a run sees have to be frozen at creation, with an explicit allowlist, so later server changes do not alter an experiment.

## What changes
- `ExperimentConfigSchema` gains `mcp_servers` (`server_id`, `allowed_tools`) and `max_tool_rounds`.
- On create, `ExperimentService` checks the caller may use each server, lists its tools through a port, validates the allowlist (required, tools must exist) and freezes a snapshot (name, description, input_schema, hash) in the config. The snapshot holds no secrets and no server URL.

## Out of scope
Executing tool calls in the runner, API for managing servers, production wiring of the tool-listing port (SSRF-pinned client).
