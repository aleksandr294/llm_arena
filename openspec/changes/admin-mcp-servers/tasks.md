## 1. Scoping

- [x] 1.1 Add `McpServer` to the panel's scoped models (superadmin: external
  servers only; others: none) in `admin/core.py`.

## 2. Admin class

- [x] 2.1 Add `admin/mcp_servers/admin.py` with `McpServerAdmin` (excluded
  columns, form-only `secret`/`secret_args`, superadmin-only permissions,
  `save_model` through `McpServerService`) and register the module.

## 3. Tests and docs

- [x] 3.1 Add panel tests (`tests/admin/test_panel_mcp_servers.py`) and
  update the scoping tests if they enumerate models.
- [x] 3.2 Document the feature in `docs/admin-panel.md`.
- [x] 3.3 Run ruff, black, mypy and the tests that need no services.
