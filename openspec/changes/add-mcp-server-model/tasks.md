# Tasks

Branch: `feat/add-mcp-server-model`.
Kan card: `xqgvzs9ds4wn` (feature label `MCP Tools`, card 1 of 12).

## 1. Credential cipher and setting

- [x] 1.1 Add `cryptography` as a runtime dependency with Poetry (pin the
  minor version as for other deps). Verify that `poetry lock` succeeds,
  `poetry run python -c "import cryptography.fernet"` works, and
  `poetry run pip-audit` is clean or each finding is explained. Record the
  audit as not run when offline.
- [x] 1.2 Add `credentials_encryption_keys: SecretStr | None` to
  `SettingsSchema`. It is a comma-separated list where blank means unset,
  and every entry is validated as a Fernet key with an error that names the
  setting but not the value. Add it to `.env.example` with a key-generation
  hint. Verify with `tests/test_config.py` cases: valid single key, two keys,
  blank, an invalid entry whose error does not contain the value.
- [x] 1.3 Add `CredentialCipher` (`encrypt`, `decrypt`, `rotate`) on
  `MultiFernet` in `components/core/crypto.py`, and
  `CredentialDecryptionError` in `components/core/exceptions.py`. Verify
  with `tests/core/test_crypto.py`: round trip, rotation (A then `B,A`,
  rotated token decrypts with B alone), tampered token raises an error whose
  message contains neither the token nor the key, wrong key fails.

## 2. Model and migration

- [x] 2.1 Add `components/mcp_servers/enums.py` (`McpTransport`:
  `streamable_http`, `sse`; `McpAuthType`: `none`, `bearer`,
  `api_key_header`, `basic`) and `exceptions.py`
  (`McpServerNotFoundError`, `McpServerNameConflictError`,
  `CredentialEncryptionNotConfiguredError`), keeping both leaf modules.
  Verify that `ruff`/`mypy` pass and that the import-rule test (if present
  in `tests/`) passes.
- [x] 2.2 Add the `McpServer` model as in design §2 and §6 (nullable
  `organization_id` and `owner_id` RESTRICT, `name`/`name_lower`,
  `auth_type`, `auth_params`, `additional_args`, `encrypted_credentials`,
  `has_secret`, `secret_args_keys`, `is_active`, `created_at`,
  `updated_at`, the two partial unique indexes and an index on
  `organization_id`). Verify that the model loads in `Base.metadata`.
- [x] 2.3 Write migration `0011` (revises the head `0009`) with a docstring as in the
  other migrations. Verify that upgrade and downgrade run on an empty test
  database, that `alembic check` reports no drift from the models, and that
  the existing migration tests in `tests/migrations` pass.

## 3. Schemas and validation

- [x] 3.1 Add `validate_args` in `components/mcp_servers/utils.py`
  (design §5): size 8 KiB, depth 5, no NUL/CR/LF in any key or string,
  interpreted `headers`/`query_params`/`timeout_seconds`, reserved headers
  ignoring case. Verify with unit tests in
  `tests/mcp_servers/test_utils.py` for each rule, including unknown keys
  kept unchanged.
- [x] 3.2 Add the schemas in `components/mcp_servers/schemas.py`:
  the auth discriminated union with `SecretStr` secrets, a header-name
  pattern for `api_key_header`, `McpServerCreateSchema`,
  `McpServerUpdateSchema` and `McpServerSchema` (read: `has_secret`,
  `secret_args_keys`, no secret fields). Set `hide_input_in_errors=True`.
  URL validation follows the spec (http/https, host required, ≤ 2048, no
  userinfo, fragment, whitespace or control characters, not echoed in
  errors). The model validator rejects the same header in both argument
  sets and the auth header in either set. Verify with
  `tests/mcp_servers/test_schemas.py` covering every scenario of the
  spec's transport, URL, auth type, argument and reserved-header
  requirements, plus validation errors that contain no secret value.
- [x] 3.3 Add hostile-input tests that use the corpus in
  `tests/security/helpers.py` for `name`, `url`, `additional_args` and
  `secret_args`. Verify that each input is rejected or stored unchanged and
  inert, never crashes or causes a 500.

## 4. Repository and service

- [x] 4.1 Add `McpServerRepository` (get, list by scope with
  `include_inactive`, add; queries only). Verify with integration tests in
  `tests/mcp_servers/test_repository.py` for list filtering by organization
  and external scope and for the inactive filter.
- [x] 4.2 Add `McpServerService` (design §7) with the cipher injected,
  `build_credential_cipher` and `build_mcp_server_service` in
  `components/mcp_servers/dependencies.py`, conflict handling in a SAVEPOINT,
  and no commits. Verify with integration tests in
  `tests/mcp_servers/test_service.py`:
  - create and read back;
  - no column of the row contains the secret (raw SQL check);
  - `decrypt_credentials` returns the original secret and `secret_args`;
  - duplicate names: same organization rejected ignoring case, different
    organizations allowed, external independent from organizations;
  - the transaction is still usable after a conflict;
  - update keeps the credentials when `auth` is omitted and replaces them
    when it is given;
  - a deactivated server is hidden from the list but readable by id;
  - with no cipher, a secret-bearing create is rejected and a `none` create
    succeeds.

## 5. Docs and checks

- [x] 5.1 Document the component and key management (generation, backup,
  rotation) in a new
  `docs/mcp-servers.md` linked from `README.md`. In `docs/security.md`, add
  the accepted risk about keys in the process environment and a findings
  register entry if the review produces one. Verify with the doc pointer
  test `tests/security/test_security_doc_pointers.py`.
- [x] 5.2 Run `pytest`, `ruff check` (including the `S` command from
  `docs/security.md`), `black --check`, `mypy`, `pip-audit` and
  `openspec validate add-mcp-server-model --strict`. Report real results.

## 6. Review rework: re-encryption and lost keys

- [x] 6.1 Add `McpServerRepository.list_encrypted` and `replace_token`
  (compare-and-swap, `updated_at` kept), `McpServerService.rotate_credentials`
  and the `python cli.py rotate-credentials` command. Verify with
  `tests/mcp_servers/test_service.py` (all scopes and inactive rows move to
  the first key, idempotent, unreadable rows reported and unchanged, no
  cipher rejected, concurrent update wins) and `tests/mcp_servers/test_cli.py`
  (output and exit codes).
- [x] 6.2 Let an update that supplies both `auth` and `secret_args` skip
  decrypting the stored credentials, so lost credentials can be replaced.
  Verify with `test_lost_credentials_can_be_replaced`.
- [x] 6.3 Document the rotation command and the lost-key recovery procedure
  in `docs/mcp-servers.md`, the README command table and `docs/security.md`.

## Workflow follow-up

- After the reviewer agent: move card `xqgvzs9ds4wn` to `Review` with the
  outcome (kan-review skill). Commit, push and open the PR per CLAUDE.md.
- Archive the change after the PR is merged.
