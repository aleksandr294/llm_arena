# LLM Arena for Developers

[![CI](https://github.com/aleksandr294/llm_arena/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/aleksandr294/llm_arena/actions/workflows/ci.yml?query=branch%3Amain)
[![Coverage](https://raw.githubusercontent.com/aleksandr294/llm_arena/badges/coverage.svg)](docs/ci.md#test-coverage-badge)

## Summary

LLM Arena is a backend platform for evaluating and comparing LLM providers
and models. The goal is reliable, reproducible evaluation rather than simply
showing responses side by side.

You can:

- create and manage datasets of evaluation cases;
- configure and run experiments that send the cases to several models
  (OpenAI and Anthropic today) through a worker;
- judge the stored responses with deterministic evaluators;
- compare quality, latency, token usage, estimated cost and error rates per
  model and export the results as JSON or CSV;
- keep the data separated per organization, with roles and an optional
  admin panel (read-only apart from blocking/unblocking organizations).

Results are stored case by case, so a partial failure never loses the
successful ones, and failed cases can be retried on their own. Measured
values (tokens, latency) are kept apart from estimated ones (cost), and a
metric a provider did not report is stored as unknown, not as zero.

`CLAUDE.md` holds the architecture rules and conventions that contributors
(human or agent) follow.

## Examples: before → after

Three short cases that show what the platform does. All inputs are
synthetic (no real emails, addresses or keys).

> **Status of the results.** Model answers, latencies and costs may only be
> copied here from a real run, with the model name and the run date next to
> them. This section was written without provider access, so every result
> field below is marked **not yet recorded** instead of showing made-up
> numbers. To fill it in, run the experiment with the commands in
> [Experiments API](docs/experiments-api.md) and paste the stored values
> together with the model and date.

### Example 1. One question, two models, each judged

**Situation.** You must choose a model for a support bot that answers a
simple factual question. Before: you paste the question into two chat
windows and compare by eye. After: both answers are stored per case and
judged by the same deterministic check.

**Input.** One dataset case, two targets (one OpenAI, one Anthropic model)
and two evaluators:

- question: `What is the capital of France? Answer in one word.`
- `exact_match` against `Paris` (case-insensitive);
- `not_contains` with `["sorry"]`.

**What the system answers.** For each model one stored result with its text,
the verdict of every evaluator and the reason for it.

| Model (date of run) | Answer | `exact_match` | `not_contains` | Explanation |
| --- | --- | --- | --- | --- |
| _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ |
| _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ |

**Why it matters.** The verdict comes from a fixed rule, not from opinion,
so the same answer always gets the same score, and the stored evaluator
config explains how the score was produced.

<details>
<summary>Raw JSON (request)</summary>

```json
{"evaluators": [
  {"id": "exact", "type": "exact_match", "case_sensitive": false},
  {"id": "no_apology", "type": "not_contains", "values": ["sorry"]}
]}
```

Stored results: `GET /api/v1/experiments/<experiment_id>/results`.
The response JSON of a real run goes here, with model and date.

</details>

### Example 2. Quality / speed / cost and which model to pick

**Situation.** Two models both answer the whole dataset. Before: "model A
felt better". After: one comparison table.

**Input.** The finished experiment from Example 1 extended to the whole
dataset, plus a pricing file (see [Metrics API](docs/metrics-api.md)).

**What the system answers.** A per-model summary: pass rate of the
evaluators, latency, token usage, error rate and **estimated** cost.

| Model (date of run) | Quality (pass rate) | Speed (latency) | Cost (**estimated**) |
| --- | --- | --- | --- |
| _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ |
| _not yet recorded_ | _not yet recorded_ | _not yet recorded_ | _not yet recorded_ |

Verdict (written from the real table once it exists): which model to choose
for quality-critical answers, which one when speed or price matters more.

**Why it matters.** Tokens and latency are measured; cost is only an
estimate computed from the pricing version you supplied, and the version is
stored with it. A metric the provider did not report is shown as unknown,
not as zero.

<details>
<summary>Raw JSON (request)</summary>

```bash
curl -H "Authorization: Bearer $TOKEN" \
  localhost:8000/api/v1/experiments/<experiment_id>/metrics
```

The response of a real run goes here, with model and date.

</details>

### Example 3. A model fails, the rest is kept, the failed case is retried

**Situation.** During a run one provider returns an error (for example a
rate limit or a timeout) on some cases. Before: the whole batch is rerun.
After: only the failed cases are rerun.

**Input.** A running experiment, then
`POST /api/v1/experiments/<experiment_id>/retry-failed`.

**What the system answers.**

1. The experiment ends as `partially_failed`. Succeeded results keep their
   text and metrics; the failed ones are stored with an explicit error.
2. `retry-failed` moves only the failed results back to `pending` and
   returns `{"experiment": {...}, "enqueued": N}`, where `N` is the number
   of failed results. Succeeded results are not touched.

Observed counts and error text of a real run: _not yet recorded_.

**Why it matters.** One flaky provider call does not cost you the other
results or a full rerun, and a failure is reported, not hidden.
`enqueued` only means the tasks were submitted: check `status_counts`
to see that they actually ran.

<details>
<summary>Raw JSON (request)</summary>

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'localhost:8000/api/v1/experiments/<experiment_id>/results?status=failed'
curl -H "Authorization: Bearer $TOKEN" -X POST \
  localhost:8000/api/v1/experiments/<experiment_id>/retry-failed
```

The responses of a real run go here, with model and date.

</details>

## Technical Stack

Versions come from `pyproject.toml`, `poetry.lock`, the `Dockerfile` and
`docker-compose.yml`.

| area | choice |
| --- | --- |
| Language | Python 3.12 or newer (`>=3.12,<4.0`); the Docker image uses `python:3.12-slim` |
| API | FastAPI, Uvicorn, Pydantic v2, pydantic-settings |
| Database | PostgreSQL 17 (`postgres:17` image), SQLAlchemy 2 (async) with asyncpg, Alembic migrations |
| Background work | Taskiq with `taskiq-aio-pika` on RabbitMQ 3.13 (`rabbitmq:3.13-management` image) |
| LLM providers | OpenAI SDK, Anthropic SDK (behind a shared provider interface) |
| Security | PyJWT (access tokens), argon2-cffi (password hashes) |
| CLI | Typer |
| Admin panel | fastadmin `~0.10` (optional, off by default) |
| Packaging | Poetry (virtualenv in `.venv`, see `poetry.toml`) |
| Quality | Ruff, Black (80 columns), mypy (strict), pre-commit, pytest with pytest-asyncio |
| Containers | Docker and Docker Compose (`docker-compose.yml`), see below for Podman |

Exact locked versions are in `poetry.lock`.

### Docker Compose or Podman

`docker-compose.yml` defines four services: `api`, `worker`, `postgres` and
`rabbitmq`.

- Docker: `docker compose ...` (verified with Docker 29 and Compose v5).
- Podman: Podman 5.7 is installed on the development machine and
  `podman compose` is a thin wrapper that runs an external compose provider;
  here it resolves to the same Docker Compose plugin (`podman compose
  version` prints the Compose version). Starting this stack with Podman
  (rootless networking, the `x-app` YAML anchors, health-check conditions)
  was **not tested**. If you try it, use `podman compose up -d postgres
  rabbitmq` in place of the `docker compose` commands below and check that
  both containers become healthy.

## How to start locally

### Prerequisites

- Python 3.12 or newer and [Poetry](https://python-poetry.org/)
- Docker with Compose (or Podman, untested, see above) for PostgreSQL and
  RabbitMQ
- optional: an OpenAI and/or Anthropic API key to run real experiments

### Setup

```bash
poetry install
cp .env.example .env          # then edit it, see below
docker compose up -d postgres rabbitmq
set -a; . ./.env; set +a      # export settings for local commands
```

Edit `.env`:

- Replace the `change-me` passwords. `DATABASE_URL`, `RABBITMQ_URL` and the
  `POSTGRES_*` / `RABBITMQ_DEFAULT_*` values used by docker compose must
  agree.
- `JWT_SECRET_KEY` is **required**: at least 32 random characters. The
  placeholder from `.env.example` is rejected at startup. Generate one with

  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

- Optional: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` (a provider without a key
  is unavailable), `LLM_MAX_CONCURRENCY`, `MAX_STORED_RESPONSE_CHARS` (default
  1000000; longer model output is stored cut with a marker and flagged
  `response_truncated`), `PRICING_FILE` (see
  `docs/pricing.example.json`), `API_DOCS_ENABLED`.
- Optional HTTP hardening: `MAX_REQUEST_BODY_BYTES` (default 2097152; a
  larger body gets `413`) and `HSTS_MAX_AGE_SECONDS` (default 0 = no
  `Strict-Transport-Security` header; set it only behind HTTPS). See
  `docs/security.md`. Docker Compose passes these two and
  `MAX_STORED_RESPONSE_CHARS` to the containers; the other optional settings
  are not passed yet.
- Optional: `ADMIN_SECRET_KEY` (at least 32 characters, different from
  `JWT_SECRET_KEY`) turns the admin panel on; leave it empty to keep it off.
  Set `ADMIN_SESSION_COOKIE_SECURE=false` only for plain-HTTP development.

Never commit `.env`.

### Prepare the database

```bash
alembic upgrade head
python cli.py create-superadmin --email root@example.com   # asks for a password
```

The password comes from a hidden prompt or from `SUPERADMIN_PASSWORD`; it is
never a command-line argument and is at least 12 characters.

### Run

```bash
python main.py API                       # API on API_HOST:API_PORT (default 127.0.0.1:8000)
taskiq worker taskiq_app:broker --fs-discover \
    --tasks-pattern "components/*/tasks.py"   # background worker
```

If RabbitMQ is unreachable the worker logs an `AMQPConnectionError` for the
broker URL (password masked) and retries every 5 seconds.

`API_HOST` defaults to `127.0.0.1` (loopback only) so a local run is not
exposed to the network; set `API_HOST=0.0.0.0` to listen on all interfaces.
The Compose `api` service sets it to `0.0.0.0` itself, since a published
container port is unreachable from a loopback-only listener.

The whole stack in containers (API, worker, PostgreSQL, RabbitMQ):

```bash
docker compose up --build
```

Compose reads `.env` for variable substitution only (the localhost
`DATABASE_URL`/`RABBITMQ_URL` in it are not passed to the containers; Compose
builds container URLs that point at the `postgres` and `rabbitmq` services).
Required, guarded with `${VAR:?}` (Compose stops and names the missing one):
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `RABBITMQ_DEFAULT_USER`,
`RABBITMQ_DEFAULT_PASS`, `JWT_SECRET_KEY`. Optional, with the application
default when unset: `ADMIN_SECRET_KEY`, `ADMIN_SESSION_COOKIE_SECURE`,
`ADMIN_SESSION_TTL_SECONDS`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`LLM_MAX_CONCURRENCY`, `PRICING_FILE`, `JWT_ACCESS_TTL_SECONDS`,
`JWT_REFRESH_TTL_SECONDS`, `JWT_ISSUER`, `HEALTH_CHECK_TIMEOUT_SECONDS`,
`API_DOCS_ENABLED`, `HSTS_MAX_AGE_SECONDS`, `MAX_REQUEST_BODY_BYTES`,
`MAX_STORED_RESPONSE_CHARS`, `LOG_LEVEL`, `WORKER_METRICS_PORT`,
`RABBITMQ_ERLANG_COOKIE` (an internal Erlang distribution cookie, not a
credential; it is stored in the `rabbitmq-data` volume, so leave it fixed).
Without a `.env`, every command fails (even
`docker compose up -d postgres rabbitmq`); start from `.env.example`.

`PRICING_FILE` is a path inside the container. Mount your file read-only
with an override file, for example `docker-compose.override.yml`:

```yaml
services:
  worker:
    volumes:
      - ./my-pricing.json:/app/pricing.json:ro
```

and set `PRICING_FILE=/app/pricing.json` in `.env`.

PostgreSQL and RabbitMQ data live in the named volumes `postgres-data` and
`rabbitmq-data`, so `docker compose down` followed by `up` keeps your
datasets and results. `docker compose down -v` deletes them. The worker
container has a healthcheck on its metrics endpoint.

The image runs as the unprivileged user `app` (uid 10001), and Compose
publishes PostgreSQL (5432) and RabbitMQ (5672, 15672) on `127.0.0.1` only;
the API is published on 8000. See `docs/security.md`.

The containers do not run migrations; apply `alembic upgrade head` against
the database first (for the compose database from the host, use the
`localhost` `DATABASE_URL` from `.env`).

### Check that it works

- `GET http://localhost:8000/api/v1/health/live` checks the process only.
- `GET http://localhost:8000/api/v1/health/ready` also checks PostgreSQL and
  RabbitMQ (503 if any is failing).
- Swagger UI at `http://localhost:8000/docs` (see
  [Interactive API documentation](docs/api-documentation.md)); sign in with
  `POST /api/v1/auth/login` using the superadmin you created.

## Commands

| task | command |
| --- | --- |
| Run the API | `python main.py API` |
| Run the worker | `taskiq worker taskiq_app:broker --fs-discover --tasks-pattern "components/*/tasks.py"` |
| Start PostgreSQL and RabbitMQ | `docker compose up -d postgres rabbitmq` |
| Start the whole stack | `docker compose up --build` |
| Stop the stack | `docker compose down` (keeps data; `down -v` deletes the volumes) |
| Apply migrations | `alembic upgrade head` |
| Show current revision | `alembic current` |
| New migration | `alembic revision --autogenerate -m "message"` (review it before applying; register each component's `models` in `migrations/env.py`) |
| Roll back one step | `alembic downgrade -1` or to a revision such as `alembic downgrade 0005`; downgrades can delete data, see [Migrations](docs/migrations.md) |
| Create the first superadmin | `python cli.py create-superadmin --email <email>` |
| All tests | `pytest` (integration tests drop and create tables, so `DATABASE_URL` must point at a scratch PostgreSQL database whose name contains `test`; they refuse to run otherwise, see [Testing](docs/testing.md)) |
| Tests without a database | `pytest -m "not integration"` |
| Lint | `ruff check .` |
| Format check | `black --check .` (use `black .` to format) |
| Types | `mypy` |
| Static security analysis | `poetry run ruff check --select S components api admin cli.py main.py taskiq_app.py migrations migrations/versions/*.py scripts` |
| Dependency audit (needs network) | `poetry run pip-audit` |
| SQL injection scan (sqlmap, runs in CI) | `scripts/ci_sqlmap.sh <reports-dir>`, throwaway instance only, see [CI](docs/ci.md) |
| Dynamic scan (OWASP ZAP, manual) | throwaway instance only, see [Security](docs/security.md) |
| All pre-commit hooks | `pre-commit run --all-files` |
| Real-provider tests (opt-in, cost money) | see [Testing](docs/testing.md) |
| Kan board helper | `scripts/kan.py`, see "Task tracking (Kan)" in `CLAUDE.md` |

Run `python`, `alembic`, `pytest` and the other tools inside the Poetry
environment (`poetry run ...` or an activated `.venv`). The settings must be
exported first (`set -a; . ./.env; set +a`); in particular the tests that
load the settings fail without a valid `JWT_SECRET_KEY`.

## Architecture

### Layers

Responsibilities are kept apart (details and rules in `CLAUDE.md`):

- **API layer** (`api/`): HTTP endpoints, request validation, authentication
  and response serialization. `api/v1/endpoints/` holds one module per
  resource.
- **Service layer** (`components/<name>/service.py`): business logic and the
  orchestration of datasets, experiments, evaluations and metrics.
- **Repository layer** (`components/<name>/repository.py`): persistence and
  queries, on top of `components/core/repository.py`.
- **Provider adapters** (`components/third_party/llm/providers/`): the
  OpenAI and Anthropic calls behind one interface, with normalized
  responses, token usage, errors and timeouts. `LLMService` selects the
  adapter; provider-specific behavior stays inside adapters.
- **Evaluation layer** (`components/evaluation/`): deterministic evaluators,
  separate from model generation.
- **Task layer** (`components/*/tasks.py`, `taskiq_app.py`): Taskiq tasks for
  experiment execution and evaluation.
- **Admin panel** (`admin/`): optional fastadmin views, read-only apart from
  blocking/unblocking organizations.
- **Core** (`components/core/`): settings, database and session handling,
  `BaseRepository`, access control and the cross-component exceptions, enums,
  schemas and helpers.

### Module layout

```
api/                  FastAPI app, v1 router, endpoints, Depends helpers
admin/                fastadmin panel, one package per component
components/
  core/               config, database, access, repository base, shared
                      exceptions/enums/schemas/utils
  <component>/        models, schemas, repository, service, tasks, plus
                      exceptions, enums, utils, dependencies where needed
  third_party/llm/    providers/, schemas, service, exceptions, enums
migrations/           Alembic
main.py  cli.py  taskiq_app.py  conftest.py
tests/                tests per component
docs/                 reference pages
```

Components are `auth`, `datasets`, `evaluation`, `experiments`, `metrics`,
`organizations` and `users`.

### Request flow

`endpoint -> Depends -> session -> service -> repository`

The FastAPI dependencies authenticate the caller, open one database session
for the request (`get_session`, declared with `scope="function"` so the
commit happens before the response is sent) and build the service through the
`build_*` factory of its component (`components/<name>/dependencies.py`). The
service builds its repositories from that session. The whole request is one
transaction: one commit on success, a rollback on error.

### Task flow

`Taskiq task -> session_scope -> service`

A task opens its session with `session_scope()` from
`components/core/database.py` (commit once on success, roll back on error,
always close) and passes it down in the same way. Side effects that must
follow durable data, such as publishing to the queue, are registered with
`on_commit` and run after the commit. Operations with a slow external call do
not hold a transaction open: `ExperimentRunner` splits each result into three
short operations (claim; model call with no database access; store the
outcome and finalize). Business code never calls `session.commit()`; only
`components/core/database.py` does.

### Dependency injection

Collaborators other than the database are passed through constructors (other
services, provider clients, settings values, the `enqueue` function).
Wiring happens only at the entry points: FastAPI dependencies, Taskiq tasks,
`cli.py` and the admin classes, through the `build_*` factories. There is no
DI library, and services never create sessions, settings or other services
themselves, which keeps them replaceable in tests.

### Access control and ownership

Users belong to organizations and have one of three roles: `superadmin`
(everything, no organization), `admin` (their organization) and `staff` (their
own data). Datasets and experiments carry an organization and an owner, and
every query is scoped by the caller's principal; out-of-scope rows answer
404. Role and active state are read from the database on every request. See
[Authentication and users](docs/authentication.md) and
[Access control and ownership](docs/access-control.md).

### How experiments execute

An experiment stores its configuration (prompt template, targets, evaluator
settings) and creates one result row per case and target. `start` publishes
the pending results to RabbitMQ after the data is committed; a worker handles
each result on its own.

- **Claim:** a result is claimed atomically (row lock) and gets a lease
  (1800 seconds). A result that is already finished or owned is skipped, so
  duplicate delivery is safe.
- **Lease:** a result left `running` by a crashed worker becomes reclaimable
  once its lease expires, and a worker whose lease was reclaimed cannot
  overwrite the new outcome. Calling `start` again re-enqueues pending and
  stale results.
- **Retry:** retryable provider errors (timeout, rate limit, server error)
  are retried inside the task with capped exponential backoff up to
  `max_attempts`; `retry-failed` re-runs only the failed results.
- **Partial failure:** every result is stored independently; the experiment
  becomes `completed`, `partially_failed` or `failed` when the last result
  finishes.

Details: [Experiments API](docs/experiments-api.md).

### How it scales

- API processes are stateless (no in-process session or job state), so you
  can run several behind a load balancer.
- Run as many worker processes as needed; RabbitMQ distributes the tasks.
  Each worker bounds simultaneous model requests per provider with
  `LLM_MAX_CONCURRENCY` (default 4); Taskiq's own parallelism is set with
  worker options such as `--workers` and `--max-async-tasks`.
- PostgreSQL is the single source of truth. Row locks and leases keep
  duplicate or concurrent delivery safe, and a lost message is recovered by
  calling `start` again.

Known limits:

- Concurrency is per process: there is no global rate limiter across
  workers, so total in-flight requests are roughly worker processes times
  `LLM_MAX_CONCURRENCY`.
- There is no login rate limiting (REST or admin panel); limit
  `/api/v1/auth/login` and `/admin/api/sign-in` at a proxy if the API is
  exposed.
- Swagger UI and ReDoc are off by default (`API_DOCS_ENABLED=true` enables
  them; `.env.example` does) and load assets from a CDN.

### Configuration and secrets

All settings are environment variables read by `components/core/config.py`
(see `.env.example` for the full list). Secrets (`JWT_SECRET_KEY`,
`ADMIN_SECRET_KEY`, provider keys, database and broker passwords) come only
from the environment, are held as secret values and are never logged. Do not
commit `.env`.

## Development methodology

The workflow is defined in `CLAUDE.md`; this is the short version.

- **OpenSpec:** meaningful behavior changes go through an OpenSpec change in
  `openspec/changes/<name>/` with a proposal, design, tasks and spec deltas:
  propose, apply, then archive. The `openspec-*` skills in `.claude/skills/`
  drive each step. Documentation-only changes and refactors that do not
  change behavior use a lighter flow.
- **Branches:** every feature starts on a new branch from an up-to-date
  `main` (for example `feat/<change-name>`); never work on `main` or reuse an
  earlier feature's branch.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/)
  (the `git-conventional-commits` skill). When a flow finishes, the main
  session commits, pushes the feature branch and opens a pull request against
  `main` through the GitHub MCP server, provided the branch is not `main`,
  the tree is clean, the checks passed and valid review findings are
  addressed. Merging, force-pushing, pushing `main` and bypassing checks need
  the owner's explicit authorization.
- **Task board:** tasks live on a local Kan board (`scripts/kan.py`).
  Columns are `Open`, `In-progress`, `Review` and `Done`: move a card to
  `In-progress` when work starts, to `Review` after the independent review
  (with a comment following the `kan-review` skill), and to `Done` only after
  the pull request is merged.
- **Subagents:** `coder` implements one task, `tester` adds tests and runs
  the checks, `reviewer` reviews the diff read-only (see
  [Development agents](docs/development-agents.md)). The main session
  commits, pushes and opens the pull request; subagents never do.
- **Review:** an independent review happens before a pull request, and valid
  findings are addressed.
- **Testing policy:** unit tests for domain logic and evaluators, integration
  tests for persistence and task execution, mocked provider responses for
  adapter tests, with timeouts, rate limits, malformed responses, retries,
  duplicate delivery and partial failures covered. Real-provider tests are
  separate and opt-in. A test run is only reported as passing if it was
  actually executed. There is exactly one `conftest.py`, at the repository
  root.
- **Quality gates:** `pytest`, `ruff check .`, `black --check .`, `mypy` and
  `pre-commit run --all-files` must pass.
- **Security:** no secrets in the repository or logs, imported datasets and
  model outputs are untrusted data, and provider responses are validated.

## Documentation

Reference pages (moved out of this file; content unchanged):

- [Datasets API](docs/datasets-api.md)
- [Experiments API](docs/experiments-api.md)
- [Evaluation API](docs/evaluation-api.md)
- [Metrics and comparison API](docs/metrics-api.md) (includes the pricing
  file format and the `docs/pricing.example.json` example)
- [Authentication and users](docs/authentication.md)
- [Access control and ownership](docs/access-control.md)
- [Admin panel](docs/admin-panel.md)
- [Interactive API documentation](docs/api-documentation.md)
- [Migrations](docs/migrations.md)
- [Quality checks and real-provider tests](docs/testing.md)
- [Continuous integration (pull-request workflow)](docs/ci.md)
- [Development agents](docs/development-agents.md)
- [Security checks and findings register](docs/security.md)
- [Observability: logs, metrics, Grafana](docs/observability.md)
