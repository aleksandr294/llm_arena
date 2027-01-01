# Design

## Entity
`compressors` mirrors `mcp_servers` (scope, unique case-folded names per
scope, encrypted credentials, `has_secret`, `secret_args_keys`, soft
deactivation) plus `kind`, `builtin_name`, `protocol`, `transport`. `url`,
`protocol` are NULL for builtin. For builtin, `additional_args` carries
non-secret library options; secrets are not allowed. Cross-field rules are
enforced by the create schema and, on update, by the service against the
merged row (kind cannot change).

## Reuse
Auth schemas, URL validation, args validation, the credential cipher and
`validate_mcp_url` come from `components/mcp_servers` and
`components/third_party/mcp`; nothing is copied except the small service
mechanics (name conflict via SAVEPOINT, credential columns).

## Interface
`components/third_party/compression` holds `BaseContextCompressor`, schemas,
`CompressionError`, the registry of builtins and the two remote clients.
Messages are `{"role": str, "content": str}` dicts; tools are passed through
as JSON. `stats` has optional `tokens_before`/`tokens_after` (reported by the
compressor, never invented) and the service-measured `chars_before/after`.

## Remote protocols
- `http`: `POST url` with `{messages, tools}`, vetted addresses pinned,
  no redirects, streamed body capped at `MAX_RESPONSE_BYTES`.
- `mcp`: tool `compress` called with `{messages, tools}`; the answer is the
  JSON text (or structured content) of the result, capped and validated
  identically.
Proxy mode is not offered: the provider key would pass through the proxy.

## Builtin Headroom
`headroom-ai` (Apache-2.0 per its public listing; version to be pinned when
the lockfile can be updated online) is imported lazily inside the adapter so
the platform runs without it. Its call is synchronous, so it runs in a
thread. Any failure is mapped to `CompressionError`; library text is not
echoed. The license and version could not be verified offline: recorded as
an open item in `docs/compressors.md`.

## Errors
One `CompressionError` with `kind="compression"` and a `CompressionReason`;
messages are fixed and never contain URLs, headers or message content.
