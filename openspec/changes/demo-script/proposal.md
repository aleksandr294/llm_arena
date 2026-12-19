# Proposal: One-command demo

## Why
Anyone should be able to see the platform work, and the same scenario feeds
the README GIF. Today that takes many manual API calls.

## What Changes
- `scripts/demo.py` (standard library only) uses the public HTTP API to log
  in, create a 4-case dataset, run an experiment on two cheap models, wait
  for the worker and print progress and a final table in large plain lines
  (no logs, no JSON).
- `make demo` runs it. The README documents it.
- It warns about cost and asks for confirmation before any paid request
  (`--yes` skips the prompt).
- Missing credentials, unreachable API, or a missing provider key are
  explained in plain words, never as a traceback.

## Out of scope
New endpoints, new dependencies, changes to the API or worker.

## Impact
New `scripts/demo.py`, `Makefile`, `tests/ci/test_demo.py`, README section.
