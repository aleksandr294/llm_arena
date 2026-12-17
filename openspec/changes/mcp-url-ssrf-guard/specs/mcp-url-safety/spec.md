# Spec Delta

## ADDED Requirements

### Requirement: MCP server URLs are SSRF-checked
The platform SHALL accept an MCP server URL only if it uses `https` (or `http` for a host in the dev allowlist), has no userinfo, and every address its host resolves to is globally routable. Private, loopback, link-local, cloud-metadata, reserved, unspecified and multicast addresses, in IPv4 and IPv6 (including IPv4-mapped forms), SHALL be rejected.

#### Scenario: Internal address rejected
- **WHEN** a URL's host resolves to `169.254.169.254`, `127.0.0.1`, `10.0.0.5` or `::1`
- **THEN** the URL is rejected

#### Scenario: Plain http rejected
- **WHEN** a URL uses `http` and its host is not in the dev allowlist
- **THEN** the URL is rejected

### Requirement: Validation is repeated on every connection
The URL SHALL be validated when saved and again, with fresh resolution, before each connection, and the connection SHALL use the vetted addresses.

#### Scenario: DNS rebinding
- **WHEN** a host resolved to a public address at save time resolves to an internal address at connect time
- **THEN** the connection is refused

### Requirement: Rejections do not leak internals
Rejection errors SHALL carry a generic message and SHALL NOT include the host, resolved addresses or resolver errors.

#### Scenario: Internal host rejected
- **WHEN** a URL is rejected
- **THEN** the user-facing message is identical regardless of the reason
