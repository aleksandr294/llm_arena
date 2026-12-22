# Design

## Context

Settings are the only place secrets live today: provider keys are `SecretStr`
values read from the environment, and nothing user-supplied is stored as a
secret. Components follow the `models / schemas / repository / service /
dependencies` layout, sessions come from the entry point, and
`BaseRepository` only flushes. The current migration head is `0009` (it revises `0010`). Later cards
build on this change: card 3 (client) decrypts credentials, card 4 adds the API
and access rules, and card 11 stores compressor credentials the same way.

## Goals / Non-Goals

**Goals:**
- One validated input shape per auth type, so that an invalid combination
  cannot reach the database.
- Encryption that card 11 can reuse unchanged, with rotation that needs no
  downtime.
- A service API that card 4 can wrap in endpoints without changing
  persistence.

**Non-Goals:**
- Access control: the service takes an explicit scope (organization id or
  external) and trusts the caller. Card 4 decides who may pass which scope.
- Resolving and checking the addresses a URL points to (card 2).

## Decisions

### 1. Auth as a discriminated union in input, columns in storage
Input is `auth: NoneAuth | BearerAuth | ApiKeyHeaderAuth | BasicAuth`,
discriminated by `type`. Secret fields are `SecretStr`, and the schemas set
`hide_input_in_errors=True`, so a validation error never echoes them. Storage
splits this into an `auth_type` varchar (lowercase enum value, like other
enums in the project), `auth_params` JSONB with only non-secret fields
(`header_name`, `username`), and the encrypted credentials.

`hide_input_in_errors` only protects `str(error)`. `ValidationError.errors()` still carries the raw input, including secrets (verified with pydantic 2.14), and FastAPI's default 422 echoes it. Therefore
`redacted_errors(exc)` in `components/mcp_servers/utils.py` drops `input`
and `ctx` from every error, and card 4 MUST answer 422s for these schemas
with it instead of the default handler.

*Alternative:* flat `auth_type` + `auth_params` + `secret` fields in input.
This was rejected because it needs hand-written cross-field checks, and it
lets a `none` definition carry a secret.

### 2. One encrypted blob per row
`encrypted_credentials` (text, nullable) holds one Fernet token of the JSON
`{"secret": ..., "secret_args": {...}}`. Two non-secret columns,
`has_secret` (bool) and `secret_args_keys` (JSONB list of top-level keys),
let read schemas answer without decrypting. Every change to credentials
rewrites all three columns together in the service.

*Alternative:* encrypting each field separately. That adds more ciphertext
columns and more places where they can drift apart, for no benefit, since
the secrets are always needed together when connecting.

### 3. `CredentialCipher` in `components/core/crypto.py` on Fernet/MultiFernet
`encrypt(dict) -> str`, `decrypt(str) -> dict`, `rotate(str) -> str`. Fernet
is AES-128-CBC with HMAC-SHA256 (authenticated), and the package that
implements it is the standard one. `MultiFernet` encrypts with the first key
and decrypts with any key, which gives rotation as the spec requires. Errors
are wrapped in `CredentialDecryptionError` from `components/core/exceptions.py`
without the cause's message. Because of that, there is no `key_version`
column: the token already identifies its key implicitly, and `MultiFernet`
tries each key in turn.

*Alternatives:* `pgcrypto` puts the key in SQL statements and logs; a
hand-written AES-GCM wrapper is more code to get right for the same result.

### 4. Setting `credentials_encryption_keys: SecretStr | None`
The setting is a comma-separated list. A field validator builds `Fernet(key)`
for each entry and raises a message that names the setting without the value.
A blank value means unset. `build_credential_cipher(settings)` in
`components/mcp_servers/dependencies.py` returns `None` when the setting is
unset. The service receives the cipher through its constructor, and when it
is `None` it raises `CredentialEncryptionNotConfiguredError` for any
definition that has secrets. The name is generic rather than `MCP_*` because
compressors (card 11) use the same keys.

### 5. Argument validation in one helper
`validate_args(value, *, reserved)` in `components/mcp_servers/utils.py`:
- checks the serialized size (8 KiB) and the depth (5);
- walks all keys and string values to reject NUL, CR and LF;
- validates the interpreted keys (`headers` and `query_params` as flat
  str→str maps with RFC 9110 token header names; `timeout_seconds` in
  (0, 120]);
- compares header names case-insensitively against the reserved set, which
  includes the auth header for the chosen type.

A model validator on the create/update schemas runs it on both argument sets
and checks that no header name appears in both. The values are user-defined
JSON, so validation always walks the whole structure instead of trusting
its shape.

### 6. Scope and name uniqueness
`organization_id` is a nullable foreign key (RESTRICT, like the other
organization references), and `owner_id` is a nullable foreign key to users.
`name_lower` (the case-folded name, `str.casefold()`, so `Straße` equals
`STRASSE`) is stored next to `name`. Case folding can lengthen a string
(`'İ' * 255` becomes 510 characters), so the name schema also bounds the
folded length to 255 and the column never overflows. Two partial unique indexes enforce
uniqueness: `(organization_id, name_lower) WHERE organization_id IS NOT NULL`
and `(name_lower) WHERE organization_id IS NULL`. A single composite index
would not work here, because PostgreSQL treats NULLs as distinct and
external names would never collide. The service catches the `IntegrityError`
for those two indexes inside a SAVEPOINT (`begin_nested`) and raises
`McpServerNameConflictError`, so the caller's transaction stays usable.

### 7. Service surface
`McpServerService(session, cipher)` provides:
- `create(scope, owner_id, data)`;
- `get(server_id)`;
- `list_scope(scope, include_inactive=False)`;
- `update(server_id, data)`, a partial update. Credentials are replaced only
  when `auth` or `secret_args` is given, and replacing `auth` requires the
  full new auth object including its secret;
- `deactivate(server_id)`;
- `decrypt_credentials(server)`, which card 3 uses.

The service never commits, because the entry point owns the transaction.
Read schemas (`McpServerSchema`) are built from the row only and never
decrypt.

## Risks / Trade-offs

- **All credentials lost with the key.** If the encryption key is lost,
  every stored credential is lost. → Document key backup and a recovery
  procedure in `docs/mcp-servers.md`: the command lists the unreadable
  definitions, and an update that supplies both `auth` and `secret_args`
  replaces their credentials without decrypting the old ones.
- **Re-encryption after rotation.** Rows stay readable only while the old
  key is in the list. → `python cli.py rotate-credentials` calls
  `McpServerService.rotate_credentials`, which re-encrypts every row in one
  transaction with a compare-and-swap on the token (a concurrent update
  wins) and leaves `updated_at` alone. Unreadable rows are reported, not
  raised, and the command exits with 1 so the old key is kept.
- **Usable as an exfiltration channel.** Free-form `additional_args` is shown
  to everyone who can read the definition, so users may still put secrets in
  it. → The API docs and the schema description say "not secret, use
  `secret_args`".
- **Keys in the process environment.** An attacker with access to the
  process memory can read the keys and all secrets. This is accepted and
  consistent with the provider keys. It goes into the accepted-risk section
  of `docs/security.md`.

## Migration Plan

`0011` creates `mcp_servers` with its indexes. It touches no existing table
and needs no data migration. Downgrade drops the table. Deploy order: add
`CREDENTIALS_ENCRYPTION_KEYS` to the environment first. This is optional
until card 4 exposes the API.
