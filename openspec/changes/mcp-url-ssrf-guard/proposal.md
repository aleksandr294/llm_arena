# Proposal

## Why

MCP servers are user-supplied URLs the platform will connect to. Without a
guard, a user could point one at internal services or cloud metadata
(169.254.169.254) and read the response (SSRF), including through DNS rebinding.

## What Changes

- Add `components/mcp/url_guard.py`: validates an MCP server URL (https only;
  http only for hosts in a dev allowlist setting), resolves the host and
  rejects private, loopback, link-local, metadata, reserved, multicast and
  unspecified addresses, IPv4 and IPv6 (including IPv4-mapped IPv6).
- Add settings `mcp_allow_http_hosts` (default empty) for the dev allowlist.
- The guard runs at save time and again before every connection; the
  connection step uses the freshly resolved, validated IP (anti DNS rebinding).
- Rejections raise `UnsafeMCPUrlError` with a generic user-safe message; the
  resolved address and host details are only logged, never returned.
- Out of scope: the MCP client, models, endpoints (later cards).

## Impact

New module, new settings, new tests. No existing behaviour changes.
