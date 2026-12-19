# Spec Delta

## ADDED Requirements

### Requirement: Panel sign-in uses the authentication service
The panel SHALL authenticate users and validate their sessions through `AuthService`, so that every sign-in rule applies to the panel exactly as to the REST login, including rehashing of outdated password hashes.

#### Scenario: Outdated hash is rehashed on panel sign-in
- **WHEN** a user with an outdated password hash signs in to the panel
- **THEN** the stored hash is replaced by a current one

#### Scenario: Inactive organization
- **WHEN** a user of a blocked organization signs in to the panel
- **THEN** sign-in fails like a wrong password
