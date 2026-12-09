# Tasks

## 1. Documentation

- [x] 1.1 Add the line `[![CI](https://github.com/aleksandr294/llm_arena/actions/workflows/ci.yml/badge.svg)](https://github.com/aleksandr294/llm_arena/actions/workflows/ci.yml)` directly under the `# LLM Arena for Developers` heading in `README.md`; verify with `head -3 README.md`
- [x] 1.2 Add one sentence to `docs/ci.md` saying the CI status is shown by the badge in the README; verify by reading the section

## 2. Verification

- [x] 2.1 Run `pre-commit run --all-files` and `ruff check .` and verify both pass; verify with `git diff --stat main` that only `README.md`, `docs/ci.md` and this change's files changed

## Workflow follow-up

- Archive the change after the pull request is merged.
