## Context

`McpServerService` already validates, encrypts and stores definitions. The
panel's admin classes read through a scoped session and write through the
component services (see `OrganizationAdmin`, `UserAdmin`).

## Decisions

- **Scope**: `McpServer` joins the scoped models. Superadmins see rows with
  `organization_id IS NULL`; every other role (and no principal) sees none.
  Organization-owned servers are not shown: they are managed by their owners.
- **Writes** go through `McpServerService` (create, update, deactivate) in a
  `session_scope()`; `owner_id` is the signed-in superadmin and
  `organization_id` is always NULL, whatever the payload says.
- **Secrets**: `encrypted_credentials` and `name_lower` are excluded. Form-only
  inputs `secret` (password widget) and `secret_args` (JSON object text) are
  never serialized. An empty or absent input means "keep"; a non-empty one
  replaces. Validation errors name fields only, never values.
- **Auth change**: `auth_type` (+ `auth_params`) in the payload together with
  `secret` replaces the auth; the service rules apply (a new auth carries its
  secret).
- **Deactivation only**: definitions are never deleted or reactivated here,
  as in the service.
- `has_secret` and `secret_args_keys` are shown read-only.

## Risks

- Secret inputs travel in the request body of the panel; the panel is served
  over HTTPS in production (existing guidance).
