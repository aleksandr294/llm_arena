# Spec Delta

## ADDED Requirements

### Requirement: Bounded memory on experiment creation
The system SHALL validate rendered prompt sizes from stored text lengths without loading case text, and SHALL load and render cases in bounded batches.

#### Scenario: Oversized prompt rejected
- **WHEN** a prompt would exceed the size limits
- **THEN** creation fails with a validation error and no case text is loaded
