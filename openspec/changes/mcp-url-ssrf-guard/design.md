## Decisions
- Location: `components/third_party/mcp/` (`url_guard.py`, `exceptions.py`, `enums.py`), a leaf integration with no DB or FastAPI dependency.
- Resolution goes through an injectable async resolver (default `loop.getaddrinfo`) so tests are hermetic and the service can be wired via constructor.
- Every resolved address must be globally routable (`ipaddress.is_global`); IPv4-mapped and NAT64 (`64:ff9b::/96`) and 6to4 embedded IPv4 addresses are unwrapped and checked as IPv4. One bad address rejects the whole host (mixed answers are a rebinding trick).
- DNS rebinding: validation is repeated at each connection and returns the vetted IPs so the caller connects to them rather than re-resolving.
- Dev allowlist: an allowlisted host may use `http` and may resolve to loopback/private addresses; link-local (metadata), unspecified and multicast stay blocked.
- Errors: `McpUrlRejectedError` has a fixed public message; `reason` (enum) is for logs. No host, address or resolver text is exposed.
- Connection: `build_pinned_client` dials only the vetted IPs (httpcore backend), keeping the hostname for SNI, certificate verification and Host; redirects and other hosts are refused.
- Userinfo, empty hosts, control characters, bad ports and non-http(s) schemes are rejected.
