# Design

- `McpClientPort` (a Protocol in `client.py`) is the seam the service uses:
  `list_tools`, `call_tool`, `aclose`. `McpClient` implements it with the
  SDK (`streamablehttp_client` / `sse_client` + `ClientSession`). SDK
  imports are done inside the client's connect method so that the rest of
  the application and the unit tests do not need the SDK at import time.
- A session is opened lazily per `McpService` and reused until `aclose`.
  Entering the transport and session contexts goes through one
  `AsyncExitStack`, closed by `aclose`.
- Timeouts: `connect_timeout` bounds connect+initialize, `call_timeout`
  bounds each list/call, both enforced with `asyncio.timeout` and reported
  as `McpTimeoutError`. The service constructor takes them explicitly.
- Auth: `auth.py` maps `McpAuthType` (`none`, `bearer`, `header`, `basic`)
  with params (e.g. `header_name`, `username`) and a `SecretStr` to a header
  dict. Secrets never appear in error messages or reprs.
- Errors: all derive from `McpError(kind: McpErrorKind, retryable)`. HTTP
  401/403 -> `auth`; connection/OS errors -> `connection`; timeouts ->
  `timeout`; a result with `isError` -> `McpToolError` (kind `tool`);
  malformed SDK payloads -> `malformed_response`.
- Tool result text is untrusted data; it is returned as-is and never logged.
