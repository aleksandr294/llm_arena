# Design

- `expected_tool_calls` is a real column, not metadata, so it is validated
  and bounded (at most 20 entries, name 1-200 chars, arguments bounded like
  metadata) and read by the evaluation repository.
- `BaseEvaluator.evaluate` gains `tool_calls` and `expected_tool_calls`
  keyword inputs. `tool_calls=None` means unknown (not recorded);
  `[]` means the model made no calls.
- `tool_called`: with `name` it checks that tool was called at least
  `min_times` times; without `name` it requires every tool named in the
  case's `expected_tool_calls`.
- `tool_args_match`: each expected call with `arguments` must be matched by
  some actual call of the same name whose arguments contain every expected
  key with an equal value (`mode: subset`) or equal arguments (`exact`).
- `max_tool_calls`: fails when more than `max_calls` calls were made.
- Details carry reason codes and expected-call indexes only, never tool
  names or argument values from the model (untrusted).
- Side effects: a retried case may repeat tool calls with side effects; this
  is documented, not prevented here.
