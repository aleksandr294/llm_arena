# Proposal

## Why

The Spectre orchestrator's agent sandbox has no network or database, so the
PostgreSQL/RabbitMQ tests cannot run there and attempts fail with
`tests_passed: false`. Spectre can start services and run tests itself after
the agent, but needs an environment description in the repository.

## What Changes

- Add `.spectre/devkit.yaml` (services `postgres`, `rabbitmq` from
  `docker-compose.yml`, random secrets, `.venv/bin/pytest -q -n auto`),
  mirroring the `tests` job of `.github/workflows/ci.yml`.
- Mention the file in `docs/testing.md`: why it exists and what to change
  when compose images or service names change.
- Verified: tests that read `API_HOST` / `ADMIN_SESSION_COOKIE_SECURE`
  already set or delete them via `monkeypatch`, so the compose-provided
  values do not affect them.

No production code, compose or CI changes.

## Impact

Docs and tooling config only.
