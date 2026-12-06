# Tasks

## 1. Implementation

- [x] 1.1 Add `mcp_allow_http_hosts` setting and `.env.example` entry.
- [x] 1.2 Add `components/mcp/exceptions.py` and `components/mcp/url_guard.py`.

## 2. Tests

- [x] 2.1 Add `tests/mcp/test_url_guard.py` with hostile URLs (metadata, loopback, IPv6, mapped, userinfo, rebinding, mixed DNS, error leakage).
