# Spec Delta

## Purpose

Describes how the platform stores connection definitions for MCP servers. A
definition holds the URL, transport, authentication and extra arguments of a
server, belongs to an organization or is external, and keeps its credentials
encrypted at rest.

## ADDED Requirements

### Requirement: Server definition fields
The system SHALL store each MCP server definition with a name, URL, transport, auth type, non-secret auth parameters, user-defined additional arguments, encrypted credentials, an active flag, and creation and update times. Names SHALL be 1 to 255 characters, also after case folding, and SHALL NOT contain NUL.

#### Scenario: Definition stored
- **WHEN** a valid definition with a bearer secret is stored and read back
- **THEN** every non-secret field matches what was stored, and the definition reports that it has a secret

#### Scenario: Empty name
- **WHEN** a definition with an empty name is validated
- **THEN** it is rejected with an error naming the name field

### Requirement: Network transports only
The system SHALL accept only the `streamable_http` and `sse` transports, and SHALL reject any definition that asks to start a local process, such as `stdio`.

#### Scenario: stdio rejected
- **WHEN** a definition with transport `stdio` is validated
- **THEN** it is rejected and nothing is stored

### Requirement: URL syntax
The system SHALL accept only absolute `http` or `https` URLs with a host, at most 2048 characters long, with no user information, no fragment and no whitespace or control characters. Checking the address a URL resolves to is out of scope for this requirement.

#### Scenario: Credentials in URL
- **WHEN** a definition with URL `https://user:pass@mcp.example.com/mcp` is validated
- **THEN** it is rejected, and the error does not echo the URL

#### Scenario: Unsupported scheme
- **WHEN** a definition with URL `file:///etc/passwd` or `ftp://host/` is validated
- **THEN** it is rejected

### Requirement: Ownership scope
The system SHALL store each definition either for one organization or as external, with no organization. Names SHALL be unique ignoring case within one organization, and separately among external definitions.

#### Scenario: Same name in two organizations
- **WHEN** two organizations each store a definition named `Search`
- **THEN** both are stored

#### Scenario: Duplicate name in one organization
- **WHEN** an organization stores `Search` and then `search`
- **THEN** the second is rejected as a duplicate name

#### Scenario: Full case folding
- **WHEN** an organization stores `Straße` and then `STRASSE`
- **THEN** the second is rejected as a duplicate name

#### Scenario: External and organization names are independent
- **WHEN** an external definition `Search` exists and an organization stores `Search`
- **THEN** the organization's definition is stored

### Requirement: Auth type validation
The system SHALL support the auth types `none`, `bearer`, `api_key_header` and `basic`. `none` SHALL carry no secret. `bearer` SHALL require a secret. `api_key_header` SHALL require a valid header name and a secret. `basic` SHALL require a username and a password secret. Parameters that do not belong to the type SHALL be rejected.

#### Scenario: Bearer without secret
- **WHEN** a `bearer` definition without a secret is validated
- **THEN** it is rejected

#### Scenario: API key header name invalid
- **WHEN** an `api_key_header` definition with header name `X Key\r\n` is validated
- **THEN** it is rejected

#### Scenario: None with secret
- **WHEN** a `none` definition that carries a secret is validated
- **THEN** it is rejected

### Requirement: User-defined arguments
The system SHALL accept `additional_args` and `secret_args` as JSON objects chosen by the user, each at most 8 KiB serialized and at most 5 levels deep. Their string keys and values SHALL NOT contain NUL, carriage return or line feed. Keys other than `headers`, `query_params` and `timeout_seconds` SHALL be stored unchanged.

#### Scenario: Unknown keys kept
- **WHEN** a definition with `additional_args` `{"region": "eu", "headers": {"X-Trace": "1"}}` is stored and read back
- **THEN** both keys are returned unchanged

#### Scenario: Header injection
- **WHEN** `additional_args` contains a header value with a line break
- **THEN** the definition is rejected

#### Scenario: Oversized arguments
- **WHEN** `additional_args` serializes to more than 8 KiB or nests deeper than 5 levels
- **THEN** the definition is rejected

### Requirement: Interpreted argument keys
The system SHALL validate `headers` and `query_params` as flat maps from non-empty strings to strings, header names as valid HTTP field names, and `timeout_seconds` as a number greater than 0 and at most 120.

#### Scenario: Invalid timeout
- **WHEN** `additional_args` has `timeout_seconds` 0 or 1000
- **THEN** the definition is rejected

#### Scenario: Nested header value
- **WHEN** `additional_args.headers` maps a header to an object
- **THEN** the definition is rejected

### Requirement: Reserved headers
The system SHALL reject headers in `additional_args` or `secret_args` named `Host`, `Content-Length`, `Transfer-Encoding` or `Connection`, or named like the header the auth type sets (`Authorization` for `bearer` and `basic`, the configured name for `api_key_header`), ignoring case. A header name SHALL NOT appear in both argument sets.

#### Scenario: Auth header overridden
- **WHEN** a `bearer` definition has `additional_args.headers` `{"authorization": "x"}`
- **THEN** it is rejected

#### Scenario: Duplicate header across sets
- **WHEN** `X-Tenant` appears in both `additional_args.headers` and `secret_args.headers`
- **THEN** the definition is rejected

### Requirement: Credentials encrypted at rest
The system SHALL store the auth secret and `secret_args` only encrypted with authenticated encryption, using keys from configuration. The stored form SHALL NOT contain the plain values. Tampered ciphertext SHALL fail to decrypt rather than produce a value.

#### Scenario: No plaintext in the database
- **WHEN** a definition with secret `s3cr3t-token` is stored
- **THEN** no column of its row contains `s3cr3t-token`

#### Scenario: Tampered ciphertext
- **WHEN** the stored ciphertext is modified and then decrypted
- **THEN** decryption fails with an error that does not contain the ciphertext or key

### Requirement: Encryption key configuration and rotation
The system SHALL read one or more encryption keys from `CREDENTIALS_ENCRYPTION_KEYS`, encrypt with the first key and decrypt with any of them. An operator command SHALL re-encrypt stored credentials under the first key and report the definitions no configured key decrypts. Invalid keys SHALL fail startup with an error naming the setting but not the value. Without keys, a definition that carries secrets SHALL be rejected, and definitions without secrets SHALL still be stored.

#### Scenario: Rotation
- **WHEN** a secret is encrypted under key A and the keys become `B,A`
- **THEN** it still decrypts, and re-encrypting it uses key B

#### Scenario: Re-encrypting stored credentials
- **WHEN** definitions are encrypted under key A, the keys become `B,A` and the rotation command runs
- **THEN** every definition, in every scope and including inactive ones, decrypts with key B alone

#### Scenario: Unreadable credentials during rotation
- **WHEN** the rotation command runs and a definition was encrypted under a key that is no longer configured
- **THEN** that definition is left unchanged, its id is reported, the other definitions are re-encrypted and the command exits with a failure status

#### Scenario: Replacing lost credentials
- **WHEN** a definition's credentials cannot be decrypted and it is updated with both `auth` and `secret_args`
- **THEN** the update succeeds and the new credentials decrypt with the configured keys

#### Scenario: Invalid key
- **WHEN** `CREDENTIALS_ENCRYPTION_KEYS` contains a value that is not a valid key
- **THEN** settings fail to load with an error naming the setting and not echoing the value

#### Scenario: No keys configured
- **WHEN** no keys are configured and a `bearer` definition is stored
- **THEN** it is rejected with an error saying credential encryption is not configured

### Requirement: Secrets never exposed
The system SHALL NOT include the auth secret or `secret_args` values in logs, error messages, validation errors or read representations. A read representation SHALL expose only whether a secret is set and the key names of `secret_args`.

#### Scenario: Read representation
- **WHEN** a definition with a secret and `secret_args` `{"headers": {"X-Tenant": "t-1"}}` is read
- **THEN** the representation shows a secret is set and lists `headers`, and contains neither the secret nor `t-1`

#### Scenario: Validation error
- **WHEN** a definition with a secret fails validation for another field
- **THEN** the error does not contain the secret

### Requirement: Deactivation instead of deletion
The system SHALL deactivate definitions rather than delete them, so that later records referencing a definition stay valid. Listing SHALL return active definitions by default.

#### Scenario: Deactivated definition hidden
- **WHEN** a definition is deactivated and active definitions of its scope are listed
- **THEN** it is not in the list but can still be read by id
