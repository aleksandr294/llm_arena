## Decisions

- One private `_verified_user` carries the rules (dummy verify for unknown email or oversized password, password check, active user and organization, rehash); `login` and `verify_credentials` both use it, so REST and panel cannot diverge.
- The panel authenticates inside a `session_scope`, which commits the rehash. The connection is held during Argon2 verification; accepted for the low-traffic panel.
- Computed fields of the user admin move to `UserService.panel_details`; the scoped session is passed in, so visibility rules are unchanged. Other admin classes are out of scope.
