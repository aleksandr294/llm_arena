# Design

A static YAML file in `.spectre/` consumed by the orchestrator. It holds no
secrets: `secrets` names are filled with random values per attempt. The
database name `arena_test` contains `test`, as the test guard requires.
Compose and CI are untouched; `tests/ci/*` keep validating the compose file.
