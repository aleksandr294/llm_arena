# Proposal

## Why

The CI badge does not reflect `main`: the workflow runs only on pull requests
and manual dispatch, never on a push to `main`. There is also no coverage
measurement or badge.

## What Changes

- `ci.yml`: add a `push` trigger for `main`; runs on `main` are not cancelled.
- README CI badge bound to `?branch=main`; add a coverage badge next to it.
- Add `pytest-cov` to the dev dependencies (`poetry.lock` updated with
  `--no-update`) and measure coverage in the `tests` job (works with
  `-n auto`); configuration in `[tool.coverage.run]`.
- `scripts/coverage_badge.py` renders an SVG from `coverage.xml`; a new
  `coverage-badge` job publishes it to the `badges` branch after a push to
  `main` with `GITHUB_TOKEN`. Only this job gets `contents: write`; it never
  runs on pull requests.
- Update `docs/ci.md`.

## Capabilities

None; no spec-level behavior changes (`skip_specs: true`).

## Impact

`.github/workflows/ci.yml`, `pyproject.toml`, `poetry.lock`, `README.md`,
`docs/ci.md`, `scripts/coverage_badge.py`. No new secrets or external
services. The `badges` branch is created on the first run on `main`.
