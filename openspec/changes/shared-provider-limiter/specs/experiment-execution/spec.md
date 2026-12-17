# Spec Delta

## ADDED Requirements

### Requirement: Shared per-provider concurrency limit
The system SHALL bound concurrent provider requests per provider with one limit shared by experiment generation and `llm_judge` evaluation within a process.

#### Scenario: Judge burst
- **WHEN** more judge evaluations than the limit run for one provider
- **THEN** no more than the limit are in flight at once

#### Scenario: Generation holds the slot
- **WHEN** generation occupies every slot of a provider
- **THEN** a judge call for that provider waits until a slot is free
