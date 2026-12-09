# Proposal

## Why

The repository already has a GitHub Actions workflow (`.github/workflows/ci.yml`,
named `CI`), but its status is not visible from the README: a reader has to open
the Actions tab to see whether the main checks pass. A status badge makes the
current CI state visible at a glance and links straight to the workflow runs.

## What Changes

- Add a GitHub Actions status badge for the `ci.yml` workflow to `README.md`,
  on the line directly under the `# LLM Arena for Developers` heading. The badge
  image and its link both point at
  `https://github.com/aleksandr294/llm_arena/actions/workflows/ci.yml`.
- Mention in one sentence in `docs/ci.md` that the CI status is shown by the
  badge in the README.
- Out of scope: `.github/workflows/ci.yml` (triggers, jobs), application code,
  dependencies and `poetry.lock`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. This is a documentation-only change; no spec-level behavior changes, so
the change sets `skip_specs: true`.

## Impact

- Files: `README.md`, `docs/ci.md`.
- No code, configuration, dependency, migration or workflow changes.
