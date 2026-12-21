## Why
Deactivating an organization revokes tokens, but its already-queued results still call providers on platform keys.

## What Changes
- The runner skips (does not claim) results whose organization is inactive.
