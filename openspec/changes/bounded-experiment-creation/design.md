# Design

- `TestCaseRepository.list_sizes(dataset_id)` returns `(position, input_len,
  expected_len)` rows; `_check_rendered_sizes` consumes them via
  `rendered_length_from_sizes` (`rendered_length` delegates to it).
- `create` then pages cases with `list_page` in batches of 500, renders each
  batch, inserts it, and expunges the read-only cases from the session.
- Rendered output is identical to the previous all-at-once rendering.
