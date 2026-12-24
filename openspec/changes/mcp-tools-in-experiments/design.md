# Design

- `prompt` stays the first user turn; `messages` continue it, so existing
  callers are untouched. Roles: user, assistant (optionally with tool calls),
  tool (requires `tool_call_id`). Tool messages/calls require `tools`.
- Support is a per-adapter `supports_tools(model)` (prefix denylist of legacy
  models); `BaseLLMProvider.ensure_tools_supported` raises the error. Default
  is unsupported so new adapters opt in.
- Anthropic: `tool_use`/`tool_result` blocks; consecutive tool results are
  merged into one user turn. OpenAI: `tools` functions, `tool` role messages,
  arguments JSON-encoded/decoded.
- A response with tool calls may have empty text; empty text without tool calls
  stays malformed.
