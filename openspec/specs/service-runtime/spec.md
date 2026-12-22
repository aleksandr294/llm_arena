# service-runtime Specification

## Purpose

Defines how the backend starts, loads configuration, protects secrets, and exposes versioned HTTP endpoints including health checks.

## Requirements

### Requirement: Environment-based configuration
The system SHALL load all settings from environment variables, optionally from a local `.env` file, and SHALL fail at startup with an error naming the invalid or missing setting.

#### Scenario: Missing required setting
- **WHEN** the application starts without a required setting such as the database URL
- **THEN** startup fails and the error names the missing setting

#### Scenario: Example configuration provided
- **WHEN** a developer inspects the repository
- **THEN** `.env.example` lists every setting with placeholder values and no real credentials

### Requirement: Secrets are not exposed
The system MUST NOT write secret values (API keys, passwords, broker or database credentials) to logs or API responses.

#### Scenario: Settings rendered for diagnostics
- **WHEN** settings are logged or serialized
- **THEN** secret fields are masked

### Requirement: Versioned API routing
The system SHALL serve all business endpoints under the `/api/v1` prefix.

#### Scenario: Unknown version
- **WHEN** a client requests `/api/v2/anything`
- **THEN** the system responds with HTTP 404

### Requirement: Liveness endpoint
The system SHALL expose a liveness endpoint that returns HTTP 200 while the process is running, without checking external dependencies.

#### Scenario: Dependencies down
- **WHEN** PostgreSQL is unreachable and the liveness endpoint is requested
- **THEN** the system responds with HTTP 200

### Requirement: Readiness endpoint
The system SHALL expose a readiness endpoint that reports the status of PostgreSQL and RabbitMQ and returns HTTP 503 if any is unavailable.

#### Scenario: All dependencies healthy
- **WHEN** the readiness endpoint is requested and both dependencies respond
- **THEN** the system responds with HTTP 200 and per-dependency status `ok`

#### Scenario: Dependency unavailable
- **WHEN** the readiness endpoint is requested and PostgreSQL is unreachable
- **THEN** the system responds with HTTP 503 and reports the database as failing

### Requirement: Runnable entry point
The system SHALL start the API server via `python main.py API`.

#### Scenario: Start API
- **WHEN** a developer runs `python main.py API` with valid configuration
- **THEN** the HTTP server listens on the configured host and port

### Requirement: Settings are validated at startup
The system SHALL reject at startup a health check timeout that is not positive, access and refresh token lifetimes above their ceilings (one day and 90 days), a database URL that does not use the async PostgreSQL driver, a broker URL that is not amqp or amqps, and a JWT or admin secret with fewer than 12 distinct characters, naming the setting and never echoing a secret.

#### Scenario: Zero timeout
- **WHEN** the health check timeout is 0
- **THEN** startup fails and the error names the setting

#### Scenario: Wrong database driver
- **WHEN** the database URL uses a synchronous driver
- **THEN** startup fails and the error names DATABASE_URL without printing the URL

#### Scenario: Low-entropy secret
- **WHEN** the JWT secret is 40 repetitions of one character
- **THEN** startup fails naming the setting and not the value

### Requirement: Bounded query parameters
The system SHALL reject a list offset above 1,000,000 and an evaluator id filter longer than the maximum evaluator id with 422.

#### Scenario: Huge offset
- **WHEN** a client requests a list with offset 10,000,000
- **THEN** the response is 422

### Requirement: Clean shutdown
The system SHALL release its message broker connection and database connection pool when the application shuts down, and the operator CLI SHALL release its pool before exiting.

#### Scenario: Application shutdown
- **WHEN** the application stops after having published a task
- **THEN** the broker is shut down and the engine is disposed

### Requirement: CLI reports database errors plainly
The operator CLI SHALL answer an unreachable or failing database with a one-line error and exit status 1, without a traceback and without the connection URL.

#### Scenario: Database down
- **WHEN** `create-superadmin` runs while the database is unreachable
- **THEN** it prints a one-line error without the URL and exits with status 1
