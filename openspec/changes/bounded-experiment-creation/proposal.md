# Proposal

## Why

`ExperimentService.create` loads every case (up to 10 000 x 100 000 chars)
while the dataset row is locked, and only then checks rendered sizes.
Parallel creations on a maximal dataset can exhaust API memory.

## What Changes

- The size check uses lengths computed in SQL (`length(input)`,
  `length(expected_output)`), so an oversized request is rejected without
  loading case text.
- Cases are loaded, rendered and inserted in batches.
