# MCP servers and stored credentials

[Back to the README](../README.md)

An MCP server definition describes how the platform reaches one MCP server:
its URL, transport, authentication and extra connection arguments. This page
covers storage, validation and the HTTP API. The use of tools in experiments
is a separate change (the `MCP Tools` cards on the Kan board) and is not
available yet.

## HTTP API

Routes under `/api/v1/mcp-servers` (authentication required):

| Route | Purpose |
| ----- | ------- |
| `POST /` | Create. Belongs to the caller's organization; a superadmin creates an external server |
| `GET /` | List own organization's and external servers (all for a superadmin); `include_inactive` |
| `GET /{id}` | Read |
| `PATCH /{id}` | Partial update |
| `DELETE /{id}` | Deactivate (204); definitions are never deleted |
| `POST /{id}/test` | Connect and list tools |

Access: members of an organization (staff and admins) manage its servers;
external servers are visible to everyone and changed only by superadmins
(403 otherwise). A server the caller cannot see answers 404. Responses never
hold a secret: they show `has_secret` and `secret_args_keys`. Validation
errors (422) of these routes carry only type, location and message, never
the submitted input. URLs are checked by the SSRF guard when saved (422) and
again before each test.

`POST /{id}/test` always answers 200 for a reachable definition: `ok` true
with the `tools` (untrusted text), or `ok` false with `error_kind`
(`connection`, `auth`, `timeout`, `tool`, `malformed_response`,
`url_rejected`, `credentials_unavailable`) and a fixed message. The SDK
client is not yet bound to the validated addresses, so a DNS rebinding window
remains between the check and the connection.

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
  unreadable; see [Lost keys](#lost-keys).

### Rotation

1. Generate a new key and prepend it: `CREDENTIALS_ENCRYPTION_KEYS=new,old`.
2. Restart the API and the worker. New and updated credentials use the new
   key; existing ones still decrypt with the old one.
3. Re-encrypt the existing rows under the new key:

   ```bash
   python cli.py rotate-credentials
   ```

   It covers every scope and inactive definitions, prints
   `rotated: N, skipped: M` (skipped rows were updated concurrently and are
   already under the new key) and runs in one transaction. It is
   idempotent, so it is safe to run again. It exits with 1 and lists the
   ids of definitions that no configured key decrypts; those rows are left
   unchanged.
4. Remove the old key only after a run that exits with 0, then restart the
   API and the worker again. Removing it earlier makes the rows still
   under it unreadable.

### Lost keys

Without the key a credential was encrypted with, it cannot be recovered:
Fernet has no back door. The definition itself (name, URL, transport,
`auth.type`, `additional_args`) is kept and still readable; only its auth
secret and `secret_args` are gone, and using or partially updating it fails
with "Stored credentials could not be decrypted with the configured keys".

1. Restore the key from the backup if there is one: put it back at the end
   of `CREDENTIALS_ENCRYPTION_KEYS`, restart, and follow
   [Rotation](#rotation). Nothing else is needed.
2. Otherwise, if no key is left at all, generate a new one and configure it
   alone; if some keys are left, keep them.
3. Run `python cli.py rotate-credentials`. It re-encrypts every row that is
   still readable and lists the ids of the unreadable ones.
4. For each listed definition, obtain the secrets again from whoever
   issued them (rotate them at the MCP server if the key may have leaked
   rather than been destroyed) and update the definition with **both**
   `auth` (including its secret) and `secret_args` (`{}` if it had none).
   Supplying both replaces the stored credentials without reading them;
   supplying only one of them fails, because the other would have to be
   decrypted. A definition that will not be used again can be deactivated
   instead.
5. Run `python cli.py rotate-credentials` again; it exits with 0 once no
   unreadable definition is left.

## Errors and logs

Secrets are never logged, never included in error messages and never
returned. Validation errors must be returned through
`components.mcp_servers.utils.redacted_errors`, because pydantic keeps the
raw input, secrets included, in `ValidationError.errors()`. See the findings
register in [Security](security.md).
