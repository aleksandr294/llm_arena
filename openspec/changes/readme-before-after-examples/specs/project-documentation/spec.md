## ADDED Requirements

### Requirement: README worked examples
The README SHALL contain three worked examples (side-by-side answers with
evaluation, quality/speed/cost table with estimated cost, partial failure with
separate retry), each with situation, input, system answer and why it matters,
raw JSON inside `<details>`.

#### Scenario: No invented results
- **WHEN** an example shows a model answer or metric
- **THEN** it is from a real run with model and date next to it, or it is
  explicitly marked as not yet recorded

#### Scenario: Synthetic data
- **WHEN** an example contains input data
- **THEN** it contains no real emails, addresses or keys
