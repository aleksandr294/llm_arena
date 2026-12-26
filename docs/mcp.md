# MCP tools, tool evaluators and side effects

[Back to the README](../README.md)

MCP servers are registered and their credentials stored as described in
[MCP servers](mcp-servers.md). This page covers checking the tool calls a
model makes, and the security properties of the feature.

## Expected tool calls

A test case may carry `expected_tool_calls`, at most 20 entries:

```json
{"input": "Find the weather in Paris",
 "expected_tool_calls": [{"name": "get_weather", "arguments": {"city": "Paris"}}]}
```

`name` is 1 to 200 characters; `arguments` is optional (omitted means the
arguments are not checked) and bounded like case `metadata`. A case without
the field has no expectation.

## Tool evaluators

Configured in `evaluator_config` like any deterministic evaluator (see the
[evaluation API](evaluation-api.md)):

| Type | Parameters | Passes when |
| ---- | ---------- | ----------- |
| `tool_called` | `name`, `min_times` (default 1) | the tool was called at least `min_times` times; without `name`, every tool in the case's `expected_tool_calls` was |
| `tool_args_match` | `mode`: `subset` (default) or `exact` | each expected call with `arguments` is matched by a call of the same name whose arguments contain the expected ones (`subset`) or equal them (`exact`) |
| `max_tool_calls` | `max_calls` | the model made at most `max_calls` calls |

An evaluator is `skipped` when it does not apply (`no_expected_tool_calls`,
`no_expected_arguments`) and also when the calls were not recorded
(`tool_calls_unavailable`): unknown is never turned into a pass or a fail.
Zero recorded calls is a real answer, not unknown. Details hold reason codes
and expected-call indexes only, never tool names or argument values, which
come from the model and are untrusted.

The evaluators judge the calls handed to them. Recording the calls a model
made during an experiment belongs to the experiment runner and is not part
of this change, so until it lands every tool evaluator reports
`tool_calls_unavailable`.

## Configuration

There is no MCP-specific setting beyond `CREDENTIALS_ENCRYPTION_KEYS` and
`MCP_DEV_HTTP_HOSTS` (development only), both in `.env.example`.

## Security

Register entries are in [Security checks](security.md#mcp-tools-and-side-effects).

- **SSRF:** server URLs pass the URL guard when saved and before every
  connection; see [MCP server URLs](security.md#mcp-server-urls-ssrf).
- **Secrets:** credentials are stored encrypted and never returned or
  logged; tool arguments and results are untrusted and kept out of logs and
  evaluator details.
- **Side effects on retries:** a tool may change the outside world (send a
  message, write a record). A retried or redelivered case can call it again.
  Register only servers whose tools are idempotent or safe to repeat for
  evaluation, and prefer read-only servers. The platform does not undo or
  deduplicate tool side effects.
