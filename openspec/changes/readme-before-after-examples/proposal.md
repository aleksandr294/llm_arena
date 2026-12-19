## Why

The README explains the architecture but shows no concrete cases. Readers
should see the value of the platform in three worked "before → after"
examples instead of raw JSON.

## What Changes

- Add an "Examples" section to `README.md` with three examples: two models
  side by side on one question, a quality/speed/cost table with a verdict
  (cost marked as estimated), and a partial failure with a separate retry.
- Each example has: situation, input, system answer, why it matters; raw JSON
  sits in a collapsible `<details>` block.
- Real-run results (model name, date) are filled in only from actual runs.
  Without provider access, result fields are marked as "not yet recorded".
- Synthetic data only.

## Capabilities

### New Capabilities
- `project-documentation`: README worked examples.

## Impact

Documentation only (`README.md`). No code, schema or API change.
