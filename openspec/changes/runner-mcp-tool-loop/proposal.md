# Proposal: Runner tool-calling loop (MCP 8/12)

## Why
Experiments can name MCP servers and freeze a tool snapshot, and the LLM layer can request tool calls, but the runner still makes a single model call. It must execute the tools the model asks for and feed results back.

## What changes
- `ExperimentRunner` runs `generate -> tool_calls -> McpService.call_tool -> generate`, bounded by `max_tool_rounds` and a total deadline, with no database session open.
- Tools that differ from the frozen snapshot fail the result with kind `configuration`.
- One semaphore per MCP server; one MCP session per result (closed in all paths, including cancellation).
- Usage and latency are summed over the turns (unknown if any turn is unknown).
- A production opener (`build_mcp_opener`) loads the server in a short session and builds the connection.

## Limitations (documented)
Retries after a failed model call continue the same conversation, but redelivery or a lease reclaim restarts the result and calls the tools again. Only read-only (idempotent) tools are supported.

## Out of scope
API/UI changes, persisting the tool trace.
