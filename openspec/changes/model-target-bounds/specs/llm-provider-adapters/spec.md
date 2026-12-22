# Spec Delta

## ADDED Requirements

### Requirement: Bounded model name
The system SHALL reject a model target whose model name is empty, longer than 200 characters or contains a NUL character with a validation error (422 over HTTP).

#### Scenario: Oversized or NUL model name
- **WHEN** a model target has a 300-character name or a name containing NUL
- **THEN** validation fails and nothing is persisted
