# Proposal

## Why

Change B of the MCP series (card 6/12): experiments will let models call MCP
tools. The LLM layer must first support tool calling provider-neutrally.

## What Changes

- `LLMRequestSchema` gains `tools` and `messages` (conversation history after
  the prompt); `LLMResponseSchema` gains `tool_calls`.
- New schemas `LLMToolSchema`, `LLMToolCallSchema`, `LLMMessageSchema`.
- Anthropic and OpenAI adapters map these to their SDK formats (including
  streamed OpenAI tool-call deltas). Business logic stays provider-neutral.
- `ToolCallingNotSupportedError` is raised for a provider/model without tool
  support, before any SDK call.
- Malformed tool calls (bad id/name, non-object or invalid JSON arguments)
  become `MALFORMED_RESPONSE`.

Out of scope: running tools, MCP wiring, persistence, experiments.

## Impact

No migrations or configuration changes. Existing text-only behavior is
unchanged.
