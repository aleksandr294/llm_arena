## Why
MCP server URLs are user-supplied and the platform will connect to them from the backend. Without validation a user can point the platform at internal services or cloud metadata endpoints (SSRF), including through DNS rebinding.

## What Changes
- Add an MCP URL guard (`components/third_party/mcp`) that accepts only `https` URLs, resolves the host and rejects private, loopback, link-local, metadata, reserved and otherwise non-global addresses (IPv4 and IPv6, including IPv4-mapped/NAT64 forms).
- `http` is accepted only for hosts in the `MCP_DEV_HTTP_HOSTS` setting (dev allowlist, empty by default).
- The guard is meant to run at save time and again on every connection; it returns the vetted addresses so the connection can be pinned to them.
- Rejections carry a generic public message; the internal reason is a code for logs only and never includes hosts or addresses.
- Hostile-URL tests.

## Impact
New setting `MCP_DEV_HTTP_HOSTS`; no schema or migration changes; no endpoints yet (callers arrive in later MCP changes).
