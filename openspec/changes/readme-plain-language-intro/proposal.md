# Proposal

## Why

The README opens with developer vocabulary (datasets of evaluation cases,
providers, deterministic evaluators). A non-technical reader cannot tell in
30 seconds what the project is, what problem it solves or how it works.
Kan card 1/5 of the presentation series asks for a plain-language first
screen with a diagram.

## What Changes

- Add a plain-English opening to `README.md`: one-sentence description and
  "Problem", "What it does", "Who it is for", "How it works" (3-4 steps).
- Explain it with an exam analogy for AI models.
- Add a Mermaid diagram of the data path in plain words.
- Add a mini glossary: model (LLM), dataset, experiment, evaluator,
  latency, tokens.
- Put all existing technical content under a "For developers" heading.
  Nothing is removed.
- Every claim is limited to what the code does today.

No code, API or migration changes.
