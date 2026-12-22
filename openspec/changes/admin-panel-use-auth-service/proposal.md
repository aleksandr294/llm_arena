## Why

The panel's sign-in (`UserAdmin.authenticate`, `_active_principal`) duplicates `AuthService.login`/`_is_active` and skips the Argon2 rehash, so a change to the login rules (such as lockout) would reach REST but not the panel. Admin classes also build `select(...)` and call repositories directly.

## What Changes

- `AuthService.verify_credentials(email, password) -> Principal | None` and `AuthService.principal_for(user_id)`; `login` shares the same verification.
- The user admin class signs in and validates sessions through them, and reads its computed fields and visible ids through `UserService`.
- Removes the panel's own copies of the active-user check, the password length cap and the dummy verify.

## Impact

`components/auth/service.py`, `components/users/{service,repository}.py`, `admin/users/admin.py`. No API or schema change.
