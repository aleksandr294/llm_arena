# Context compressors

A compressor shrinks a conversation (`messages`, plus `tools` as context)
before it is sent to a provider. This page covers the definitions, API and
trust model; using a compressor inside experiments is a later change.

## Definitions

`/api/v1/compressors` (create, list, get, `PATCH`, `DELETE` = deactivate,
`POST /{id}/test`) follows the rules of [MCP servers](mcp-servers.md): an
organization's compressors are managed by its members, external ones
(`organization_id` null) are visible to all and managed by superadmins
(API or admin panel). Secrets are write-only (`has_secret`,
`secret_args_keys`); 422 answers never echo the request.
`python cli.py rotate-credentials` also re-encrypts compressor credentials.

| `kind` | Fields |
|--------|--------|
| `builtin` | `builtin_name` (closed set: `headroom`), `additional_args` = library options (`model`). No URL, auth or secrets. |
| `remote` | `url`, `protocol` (`mcp` or `http`), `transport` (`mcp` only, default `streamable_http`), `auth`, `additional_args`, `secret_args` |

`kind`, `builtin_name` and `protocol` cannot be changed after creation.

## Remote protocols

Both send `{"messages": [{"role", "content"}], "tools": [...]}` and expect
`{"messages": [...], "stats": {"tokens_before", "tokens_after"}}`.

- `http`: `POST <url>`; connects only to the addresses vetted by the SSRF
  guard and never follows redirects.
- `mcp`: calls the tool `compress` of an MCP server (structured content, or
  JSON text).

Proxy mode (a compressor in front of the provider) is not supported: the
provider API key would pass through it.

## Untrusted answers

The answer is bounded and validated: body at most 4 MiB, at most as many
messages as sent, only roles that were sent, no growth in total text, extra
or mistyped fields rejected. Stats are reported values: anything missing or
invalid is `null` (unknown), never estimated. `chars_before/after` are
measured by the platform. Failures are `CompressionError` (`kind`
`compression`) with a `reason`: `unavailable`, `connection`, `auth`,
`timeout`, `malformed_response`, `too_large`, `invalid_request`, `failed`;
messages never carry URLs, header values or content.

## Headroom

`headroom-ai` ([Headroom SDK](https://pypi.org/project/headroom-ai/)) is
imported lazily and is not in `pyproject.toml`: no network was available to
verify the upstream repository, its license or to lock a version. Before
enabling it in production, review the license, pin an exact version with
`poetry add`, and check `headroom.compress(messages, model=...)` against that
version (the adapter reads `.messages`, `.tokens_before`, `.tokens_after`
from the result). Without the package a builtin Headroom compressor reports
`unavailable`.

## Known limits

The MCP protocol uses the same SDK client as MCP servers, which validates the
URL but does not pin the resolved addresses (see [MCP](mcp.md)); the HTTP
protocol does pin them.
