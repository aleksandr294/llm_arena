# Proposal

## Why

Long conversations and tool results inflate prompts. Change B of the MCP
series (card 11/12) adds pluggable context compressors: a definition users
register and select, and a shared interface the experiment runner can call
later. Change A (`add-mcp-server-*`) already provides the encrypted
credentials, `additional_args` and SSRF guard that remote compressors reuse.

## What Changes

- New component `components/compressors` with the `Compressor` entity
  (table `compressors`, migration 0014), owned by an organization or
  external (`organization_id` NULL, managed by superadmins), like
  `McpServer`.
- `kind=builtin`: an in-process library chosen from a closed set. The first
  is `headroom` (Headroom SDK, PyPI `headroom-ai`), imported lazily; when the
  package is not installed the compressor reports `unavailable`.
- `kind=remote`: an external service by URL with protocol `mcp` (an MCP
  server exposing the tool `compress`) or `http` (`POST {messages, tools}`
  -> `{messages, stats}`). Reuses `auth_type`, encrypted secrets,
  `additional_args` and the SSRF guard (the HTTP protocol uses the
  DNS-pinned client).
- `BaseContextCompressor.compress(messages, tools) -> CompressionResult`
  (messages + stats) in `components/third_party/compression`, with
  normalized `CompressionError` (`kind` = `compression`, plus a `reason`).
- The remote answer is untrusted: body size cap, schema validation, message
  count/size limits, and the result may not grow the request.
- API `/api/v1/compressors` (create, list, get, update, deactivate,
  `POST /{id}/test`), admin panel for external compressors, key rotation
  covers compressors.
- Tests including hostile input; `docs/compressors.md`.

Out of scope: proxy mode in front of the provider (provider keys would pass
through it, so it is not supported), wiring compressors into experiments
(later card), adding `headroom-ai` to the lockfile (no network here).

## Impact

Migration 0014 (new table only). No new configuration. `headroom-ai` is an
optional runtime dependency, not added to `pyproject.toml`.
