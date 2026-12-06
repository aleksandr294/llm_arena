# Spec Delta

## ADDED Requirements

### Requirement: MCP URLs must be https
The system SHALL accept an MCP server URL only with the https scheme, except http for hosts listed in the dev allowlist setting.

#### Scenario: http rejected
- **WHEN** an http URL whose host is not allowlisted is validated
- **THEN** it is rejected

#### Scenario: http allowed for dev host
- **WHEN** an http URL whose host is in the allowlist is validated
- **THEN** it is accepted

### Requirement: Internal addresses are blocked
The system SHALL resolve the host and reject the URL if any address is private, loopback, link-local, metadata, reserved, multicast or unspecified, for IPv4 and IPv6, including IPv4-mapped IPv6 and literal IPs.

#### Scenario: Metadata address
- **WHEN** the URL host is or resolves to 169.254.169.254
- **THEN** it is rejected

#### Scenario: Mixed DNS answer
- **WHEN** a host resolves to one public and one private address
- **THEN** it is rejected

### Requirement: Re-validation on every connection
The system SHALL validate the URL when saved and again before each connection, using the freshly resolved addresses.

#### Scenario: DNS rebinding
- **WHEN** a host resolved to a public address at save time resolves to a private one at connect time
- **THEN** the connection validation rejects it

### Requirement: Internal details are not disclosed
The system SHALL return only a generic message for rejected URLs and SHALL NOT include resolved addresses or resolver errors.

#### Scenario: Generic error
- **WHEN** a URL is rejected because it resolves to 10.0.0.5
- **THEN** the error text does not contain 10.0.0.5
