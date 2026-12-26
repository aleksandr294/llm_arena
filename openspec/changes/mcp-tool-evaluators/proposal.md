# Proposal

## Why

Change B of the MCP series (card 10/12): once models call MCP tools, the
calls themselves must be checked deterministically, and the MCP feature
needs its documentation and security register.

## What Changes

- Test cases gain an optional `expected_tool_calls` list (tool `name`,
  optional `arguments`); new nullable JSONB column, migration `0012`.
- Three deterministic evaluators: `tool_called`, `tool_args_match`,
  `max_tool_calls`. They judge the calls the model made, passed to the
  evaluator separately from the response text.
- Calls that were not recorded are unknown: the evaluators return `skipped`
  (`tool_calls_unavailable`), never an invented pass or fail.
- `docs/mcp.md` (overview, tool evaluators, side effects), `.env.example`
  note, and `docs/security.md` register entries (SSRF, secrets, side
  effects on retries).

Out of scope: running tools and persisting the calls a model made (the
experiment runner supplies them later; until then they are unavailable).

## Impact

One additive migration (`test_cases.expected_tool_calls`, existing rows
NULL). No new settings.
