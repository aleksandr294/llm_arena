# database-persistence Specification

## Purpose

Defines how the backend connects to PostgreSQL, scopes transactions, and manages schema changes through migrations.

## Requirements

### Requirement: Transactional sessions
The system SHALL provide database sessions scoped to a unit of work that commit on success and roll back on any error.

#### Scenario: Error inside unit of work
- **WHEN** an exception is raised after a write within a unit of work
- **THEN** the write is rolled back and not visible to later sessions

#### Scenario: Successful unit of work
- **WHEN** a unit of work completes without error
- **THEN** its writes are committed

### Requirement: Shared repository base
The system SHALL provide a base repository that components extend for persistence, keeping queries out of API handlers and services.

#### Scenario: Component repository
- **WHEN** a component defines a repository extending the base
- **THEN** it can create, read, update, and delete its model using the shared session

### Requirement: Migration management
The system SHALL manage schema changes through versioned migrations that can be applied to an empty database and report the current revision.

#### Scenario: Apply to empty database
- **WHEN** migrations are upgraded to head on an empty PostgreSQL database
- **THEN** the command succeeds and the database reports the head revision

#### Scenario: Model metadata discovered
- **WHEN** a component model is imported into the shared metadata
- **THEN** migration autogeneration detects its table

### Requirement: Foreign keys are indexed
The schema SHALL have an index on every foreign key column that is used to look up or delete referencing rows, including `experiments.dataset_id` and `experiment_results.test_case_id`.

#### Scenario: Dataset lookup from experiments
- **WHEN** the schema is inspected after all migrations
- **THEN** `experiments.dataset_id` and `experiment_results.test_case_id` each have an index

### Requirement: Migrations round trip with one head
The migrations SHALL apply from an empty database to head, SHALL downgrade back to base, and SHALL have exactly one head revision; the schema at head SHALL match the models, including column types.

#### Scenario: Round trip
- **WHEN** the migrations are upgraded to head and downgraded to base on an empty test database
- **THEN** both steps succeed and no tables of the application remain

#### Scenario: Two heads
- **WHEN** two migration files declare the same parent
- **THEN** the single-head test fails and names both revisions

#### Scenario: Model drift
- **WHEN** a model column type differs from the migrated schema
- **THEN** the drift check reports it

### Requirement: Commit callbacks are reliable
The system SHALL report every failure of an after-commit callback (the first one raised, the others logged by type), and SHALL discard the registered callbacks when the commit itself fails so they cannot run after a later successful commit.

#### Scenario: Two callbacks fail
- **WHEN** two after-commit callbacks raise
- **THEN** the first error is raised and the second is logged with its exception type

#### Scenario: Failed commit
- **WHEN** a commit fails and the session is committed again later
- **THEN** the callbacks registered before the failed commit do not run
