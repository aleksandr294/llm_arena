## Why
`evaluate_result` calls paid llm_judge providers even when an outcome is already stored; duplicate delivery and repeated `/evaluate` multiply cost.

## What Changes
- Read existing evaluator ids for the result in the first transaction and call only judges lacking an outcome.
- Regression test: duplicate delivery does not call the provider again.
