# Spec Delta

## ADDED Requirements

### Requirement: Compressor definitions
The system SHALL store compressor definitions owned by an organization or external (no organization, managed by superadmins), of kind `builtin` (a name from a closed set) or `remote` (URL, protocol `mcp` or `http`, auth type, encrypted secrets, `additional_args`).

#### Scenario: Builtin
- **WHEN** a builtin compressor is created with an unknown library name, or with a URL or credentials
- **THEN** the request is rejected with 422

#### Scenario: Remote
- **WHEN** a remote compressor is created without a URL or protocol
- **THEN** the request is rejected with 422

### Requirement: Compressor management API
The system SHALL expose create, list, get, update, deactivate and `POST /{id}/test` under `/api/v1/compressors` with the access rules of MCP servers and write-only secrets.

#### Scenario: Other organization
- **WHEN** a caller requests a compressor of another organization
- **THEN** the answer is 404

#### Scenario: Secrets
- **WHEN** a remote compressor with a secret is read
- **THEN** only `has_secret` and `secret_args_keys` are returned and 422 answers never echo input

### Requirement: Remote URL safety
Remote compressor URLs SHALL pass the SSRF guard when saved and before every call, and the HTTP protocol SHALL connect only to the vetted addresses without following redirects.

#### Scenario: Private address
- **WHEN** the URL resolves to a private address
- **THEN** it is rejected

### Requirement: Compression interface
Every compressor SHALL implement `compress(messages, tools)` returning compressed messages and stats, and SHALL fail only with a normalized `CompressionError` of kind `compression` carrying a reason (`unavailable`, `connection`, `auth`, `timeout`, `malformed_response`, `too_large`, `invalid_request`).

#### Scenario: Missing library
- **WHEN** a builtin library is not installed
- **THEN** compression fails with reason `unavailable`

### Requirement: Untrusted remote answer
The answer of a remote compressor SHALL be validated and bounded: unbounded bodies, wrong shapes, too many or too large messages, changed roles and a result larger than the input SHALL fail with `malformed_response` or `too_large`; stats are reported values, and missing ones are unknown (null).

#### Scenario: Oversized body
- **WHEN** the response body exceeds the limit
- **THEN** reading stops and compression fails with `too_large`
