# Design

- `validate_mcp_url(url, *, allow_http_hosts, resolver)` is async: parses the
  URL (no userinfo, host required, port valid), enforces scheme, resolves with
  `loop.getaddrinfo` and checks every returned address. Any bad address rejects
  the URL. Returns `ResolvedMCPUrl(url, host, port, addresses)`.
- Same function is called for save and for each connect; callers connect to
  `addresses[0]` (pinning) so a second resolution cannot rebind.
- Literal IPs are checked directly. Allowlisted dev hosts skip only the scheme
  rule (http permitted), not the address rule... except dev hosts are
  explicitly allowed to be loopback, since that is their purpose.
- Public error: fixed message `MCP server URL is not allowed`; reason code
  logged server-side. DNS failures yield the same public message.
- Resolver is injectable for tests (DI per CLAUDE.md); default uses getaddrinfo.
