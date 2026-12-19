# Design

- Standard-library `urllib` client wrapped in a small `Api` class, so tests
  swap it for a fake. Errors become `DemoError(message)`; `main` prints the
  message and returns exit code 1.
- Configuration by environment: `DEMO_API_URL` (default
  `http://127.0.0.1:8000`), `DEMO_EMAIL`, `DEMO_PASSWORD` (an existing user,
  e.g. the superadmin). `--openai-model`/`--anthropic-model` override the
  cheap defaults (`gpt-4o-mini`, `claude-haiku-4-5`).
- Flow: health check -> login -> cost warning + confirmation -> dataset ->
  cases -> experiment (contains evaluator) -> start -> poll summary until
  finished -> evaluate and wait briefly -> comparison table.
- A model whose results all fail with `authentication` is reported as "API
  key missing on the server" for that provider.
- Cost: shown as an estimate only when the server has pricing; otherwise
  "unknown" (never invented).
