# Spec Delta

## Purpose
A one-command demo of the platform through its public API.

## ADDED Requirements

### Requirement: Demo scenario
The demo SHALL create a small dataset, run an experiment on two models, wait for completion and print a final comparison table in plain lines without logs or JSON.

#### Scenario: Successful run
- **WHEN** the API and worker run and the user confirms
- **THEN** progress lines and a table with status, latency, tokens and pass rate per model are printed

### Requirement: Cost warning
The demo SHALL warn that paid provider requests will be made and ask for confirmation before creating the experiment, unless `--yes` is given.

#### Scenario: Declined
- **WHEN** the user does not confirm
- **THEN** nothing is created and the demo exits

### Requirement: Friendly failures
The demo SHALL explain missing credentials, an unreachable API or missing provider keys instead of raising a traceback.

#### Scenario: API down
- **WHEN** the API is unreachable
- **THEN** a message names the URL and how to start services, and the exit code is non-zero
