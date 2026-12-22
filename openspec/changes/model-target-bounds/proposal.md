# Proposal

## Why

`ModelTargetSchema.model` only has `min_length=1`, while the column is
`String(255)`. A 300-character name or one containing NUL passes validation and
fails at flush/JSONB, giving a 500 instead of 422. The name also reaches logs
and Prometheus labels.

## What Changes

- `ModelTargetSchema.model` gets `max_length=200` and the shared NUL check,
  like the judge model.

## Impact

- `components/third_party/llm/schemas.py`; tests in `tests/llm`.
