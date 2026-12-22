# Design

Reuse `NoNulStr`-style validation: `StringConstraints(min_length=1,
max_length=200)` plus `AfterValidator(reject_nul)` from `components.core.utils`
(leaf module, allowed import). 200 matches the judge model limit and fits the
255 column. `LLMRequestSchema.model` is built from validated targets and is not
changed.
