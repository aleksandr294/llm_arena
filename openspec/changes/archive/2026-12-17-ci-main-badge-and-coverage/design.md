# Design

- Coverage comes from `pytest --cov`; pytest-cov combines xdist worker data.
- The badge is rendered in the `tests` job (which has the report) and handed
  to the `coverage-badge` job as an artifact, so the write-privileged job runs
  no repository code and no dependency installation.
- Publishing uses plain `git` with the `GITHUB_TOKEN` passed as an HTTP
  header (masked), to an orphan `badges` branch holding only `coverage.svg`.
- `needs: tests` means a red test run publishes no badge.
