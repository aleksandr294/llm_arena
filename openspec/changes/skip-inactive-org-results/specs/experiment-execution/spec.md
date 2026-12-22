## ADDED Requirements
### Requirement: Inactive organizations make no provider calls
The runner SHALL NOT claim or send provider requests for results of an inactive organization.

#### Scenario: Deactivated after enqueue
- **WHEN** an organization is deactivated and a queued result is delivered
- **THEN** no provider call is made and the result stays pending
