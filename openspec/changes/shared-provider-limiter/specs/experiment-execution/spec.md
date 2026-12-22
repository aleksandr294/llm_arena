# Spec Delta

## ADDED Requirements

### Requirement: Shared provider concurrency limit
The system SHALL bound concurrent requests per provider with one limit shared by experiment generation and llm_judge evaluation within a process.

#### Scenario: Judge calls respect the limit
- **WHEN** more judge evaluations run than the limit allows for one provider
- **THEN** no more than the limit are in flight at once

#### Scenario: Limit is shared with generation
- **WHEN** generation holds every slot of a provider
- **THEN** a judge call for that provider waits until a slot is free
