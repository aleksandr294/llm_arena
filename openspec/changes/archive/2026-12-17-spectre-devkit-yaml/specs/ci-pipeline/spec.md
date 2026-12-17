# Spec Delta

## ADDED Requirements

### Requirement: Spectre devkit description
The repository SHALL provide `.spectre/devkit.yaml` describing the services and test command the Spectre orchestrator uses, consistent with the `tests` job of the CI workflow and containing no secret values.

#### Scenario: Orchestrator runs tests with services
- **WHEN** the orchestrator reads `.spectre/devkit.yaml`
- **THEN** it starts the `postgres` and `rabbitmq` compose services with random secrets and runs `.venv/bin/pytest -q -n auto` against a database whose name contains `test`
