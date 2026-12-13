# MCP servers and stored credentials

[Back to the README](../README.md)

An MCP server definition describes how the platform reaches one MCP server:
its URL, transport, authentication and extra connection arguments. This page
covers storage and validation, which is what exists today. The HTTP API, the
SSRF checks, the client and the use of tools in experiments are separate
changes (the `MCP Tools` cards on the Kan board) and are not available yet.

## Definition

| Field | Meaning |
| ----- | ------- |
| `name` | 1–255 characters (also after case folding), trimmed; unique within its scope ignoring case (full case folding: `Straße` equals `STRASSE`) |
| scope | One organization, or external (no organization, shared platform-wide) |
| `url` | Absolute `http`/`https` URL with a host, at most 2048 characters, no user information (`user:pass@`), no fragment, no whitespace or control characters. Returned to every reader: never put a token in its query string, use `secret_args.query_params` |
| `transport` | `streamable_http` or `sse`. `stdio` is not supported: it would run a configured command on the worker |
| `auth` | See below |
| `additional_args` | Free-form JSON object, **stored in plain text and shown to every reader** |
| `secret_args` | Free-form JSON object, encrypted, never returned (reads show only its top-level keys) |
| `is_active` | Definitions are deactivated, never deleted |

### Authentication

| `auth.type` | Fields | Header it sets |
| ----------- | ------ | -------------- |
| `none` | — | — |
| `bearer` | `secret` | `Authorization` |
| `api_key_header` | `header_name`, `secret` | `header_name` |
| `basic` | `username` (no `:`), `password` | `Authorization` |

Secrets are 1–4096 characters without NUL or line breaks. Fields of another
type are rejected. Changing `auth` requires its secret again.

### Arguments

`additional_args` and `secret_args` follow the same rules: at most 8 KiB as
JSON, at most 5 levels deep, no NUL, CR or LF in any key or string. Three
keys are interpreted:

- `headers`: flat map of header name to string value;
- `query_params`: flat map of string to string;
- `timeout_seconds`: number greater than 0 and at most 120.

Every other key is stored unchanged. Headers must not be `Host`,
`Content-Length`, `Transfer-Encoding`, `Connection` or the header set by the
auth type (all compared ignoring case), and a header name must not appear in
both objects. Put anything sensitive in `secret_args`, never in
`additional_args`.

## Encryption keys

The auth secret and `secret_args` are stored as one Fernet token
(authenticated encryption), using the keys in `CREDENTIALS_ENCRYPTION_KEYS`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

- Several keys are comma-separated. The first encrypts; every key decrypts.
- Without the setting, definitions with `auth.type` `none` and empty
  `secret_args` can still be stored; anything with a secret is rejected.
- Invalid keys stop the application at startup; the error names the setting
  but never the value.
- **Back the keys up.** Losing them makes every stored credential
  unreadable; the definitions then have to be given their secrets again.

### Rotation

1. Generate a new key and prepend it: `CREDENTIALS_ENCRYPTION_KEYS=new,old`.
2. Restart the API and the worker. New and updated credentials use the new
   key; existing ones still decrypt with the old one.
3. Keep the old key in the list. Re-encrypting existing rows under the new
   key is not automated yet (the primitive exists, a command does not), so
   removing the old key makes those rows unreadable.

## Errors and logs

Secrets are never logged, never included in error messages and never
returned. Validation errors must be returned through
`components.mcp_servers.utils.redacted_errors`, because pydantic keeps the
raw input, secrets included, in `ValidationError.errors()`. See the findings
register in [Security](security.md).
