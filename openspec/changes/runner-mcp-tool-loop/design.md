# Design

- `McpOpener = async (server_id) -> McpService` is injected into the runner (`None` disables tools: a config with a snapshot then fails as `configuration`). The opener uses its own short session; the runner holds none during generation or tool calls.
- Per result: open and `list_tools` every server in the snapshot, compare each allowed tool's `tool_hash` with the snapshot; any mismatch, missing tool or tool name shared by two servers is `configuration`. Sessions are closed (shielded) in `finally`.
- Loop: up to `max_tool_rounds` tool rounds. A model that still asks for tools after the last round fails with kind `tool_rounds_exceeded`. The total deadline is `timeout_seconds * (max_tool_rounds + 1)`; each model call gets `min(timeout_seconds, remaining)`, each tool call is bounded by the remaining time. Exceeding it fails with kind `timeout`.
- Tool failures are not result failures: an error result, an MCP error, a tool not in the allowlist or invalid result is returned to the model as an error tool message (text bounded, kind only for MCP errors). Cancellation propagates.
- Per-server `asyncio.Semaphore` (process-local, size = runner concurrency) bounds tool calls.
- Totals: tokens are summed only if known in every turn, else None; latency is summed; TTFT, finish reason, request id come from the last turn.
- LLM retries re-send the same conversation; tools are not re-run. Redelivery/reclaim re-runs the whole result.
