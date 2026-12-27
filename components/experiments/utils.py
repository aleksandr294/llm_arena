"""Pure helpers: prompt rendering, final-status derivation and the
sanitizing and bounds of untrusted stored text.

Kept free of I/O so they are unit-testable without a database or a clock.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

from components.experiments.enums import ExperimentStatus, ResultStatus

INPUT_TOKEN = (
    "{input}"  # noqa: S105 - prompt template placeholder, not a password
)
EXPECTED_OUTPUT_TOKEN = "{expected_output}"  # noqa: S105 - prompt template placeholder, not a password
# Bounds on rendered prompts, checked before any prompt is built. A template
# may repeat ``{input}`` many times over many large cases, so the sizes of
# the schema fields alone do not bound what one request stores. Constants
# rather than settings: they protect the service itself and the service
# takes no settings; 200k characters fits a maximal template plus a maximal
# input and expected output.
MAX_RENDERED_PROMPT_CHARS = 200_000
MAX_TOTAL_RENDERED_CHARS = 100_000_000

_TOKEN_PATTERN = re.compile(
    re.escape(INPUT_TOKEN) + "|" + re.escape(EXPECTED_OUTPUT_TOKEN)
)
# PostgreSQL text and jsonb cannot hold NUL, and a lone surrogate cannot be
# encoded as UTF-8, so either one would make a write fail.
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")

# Bounds of the stored tool-call trace. Tool output and arguments are
# untrusted; the model itself received up to 20 000 characters of output
# (see ``experiments/tools.py``), the trace keeps a prefix.
MAX_STORED_TOOL_CALLS = 100
MAX_STORED_TOOL_OUTPUT_CHARS = 4_000
MAX_STORED_TOOL_ARGUMENTS_CHARS = 4_000
TOOL_NAME_MAX = 255
TOOL_OUTPUT_TRUNCATION_MARKER = "\n[... tool output truncated ...]"
# Key of the stored arguments when they were cut.
ARGUMENTS_PREVIEW_KEY = "truncated_preview"


def sanitize_text(value: str) -> str:
    """Drop NUL bytes and replace lone surrogates with U+FFFD."""
    return _LONE_SURROGATE.sub("�", value.replace("\x00", ""))


def bound_text(text: str, limit: int, marker: str) -> tuple[str, bool]:
    """Make the text storable and fit ``limit`` characters, marker
    included. Returns the text and whether it was cut; storable text within
    the limit is returned unchanged."""
    text = sanitize_text(text)
    if len(text) <= limit:
        return text, False
    keep = max(limit - len(marker), 0)
    return (text[:keep] + marker)[:limit], True


def bound_tool_output(text: str) -> tuple[str, bool]:
    """Storable prefix of a tool output and whether it was cut."""
    return bound_text(
        text, MAX_STORED_TOOL_OUTPUT_CHARS, TOOL_OUTPUT_TRUNCATION_MARKER
    )


def bound_tool_name(name: str) -> str:
    return sanitize_text(name)[:TOOL_NAME_MAX]


def _sanitize_json(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, Mapping):
        return {
            sanitize_text(str(k)): _sanitize_json(v) for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [_sanitize_json(v) for v in value]
    return value


def bound_tool_arguments(
    arguments: Mapping[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Storable tool arguments and whether they were replaced by a preview.

    Keys and string values are sanitized. Arguments whose JSON encoding
    exceeds the limit, or that cannot be encoded as strict JSON (too deep,
    non-finite numbers), are stored as ``{"truncated_preview": <prefix of
    the encoding>}``."""
    try:
        cleaned = _sanitize_json(arguments)
        encoded = json.dumps(cleaned, allow_nan=False, ensure_ascii=False)
    except (RecursionError, ValueError, TypeError):
        # ``repr`` of a too-deep value may recurse too; only say why.
        return {ARGUMENTS_PREVIEW_KEY: "(arguments not storable)"}, True
    if len(encoded) <= MAX_STORED_TOOL_ARGUMENTS_CHARS:
        return dict(cleaned), False
    return {
        ARGUMENTS_PREVIEW_KEY: encoded[:MAX_STORED_TOOL_ARGUMENTS_CHARS]
    }, True


def render_prompt(
    template: str, input_text: str, expected_output: str | None
) -> str:
    """Replace ``{input}`` and ``{expected_output}`` in one pass.

    A single regex pass (rather than sequential ``str.replace``) guarantees
    that inserted case values are never re-scanned, so a case whose input
    contains ``{expected_output}`` stays inert. All other braces are literal;
    ``str.format`` is deliberately avoided because it allows attribute and
    index access. A missing expected output renders as an empty string.
    """
    values = {
        INPUT_TOKEN: input_text,
        EXPECTED_OUTPUT_TOKEN: expected_output or "",
    }
    return _TOKEN_PATTERN.sub(lambda m: values[m.group(0)], template)


def rendered_length_from_sizes(
    template: str, input_len: int, expected_len: int | None
) -> int:
    """Length ``render_prompt`` would produce from the field lengths."""
    inputs = template.count(INPUT_TOKEN)
    expecteds = template.count(EXPECTED_OUTPUT_TOKEN)
    return (
        len(template)
        - inputs * len(INPUT_TOKEN)
        - expecteds * len(EXPECTED_OUTPUT_TOKEN)
        + inputs * input_len
        + expecteds * (expected_len or 0)
    )


def rendered_length(
    template: str, input_text: str, expected_output: str | None
) -> int:
    """Length ``render_prompt`` would produce, without building the string."""
    return rendered_length_from_sizes(
        template, len(input_text), len(expected_output or "")
    )


def derive_final_status(
    counts: Mapping[str, int], cancel_requested: bool
) -> ExperimentStatus | None:
    """Return the final experiment status, or ``None`` while any result is
    still pending or running."""
    if counts.get(ResultStatus.PENDING, 0) or counts.get(
        ResultStatus.RUNNING, 0
    ):
        return None
    if cancel_requested:
        return ExperimentStatus.CANCELLED
    succeeded = counts.get(ResultStatus.SUCCEEDED, 0)
    failed = counts.get(ResultStatus.FAILED, 0)
    if failed == 0 and succeeded == 0:
        # Only cancelled results remain.
        return ExperimentStatus.CANCELLED
    if failed == 0:
        return ExperimentStatus.COMPLETED
    if succeeded == 0:
        return ExperimentStatus.FAILED
    return ExperimentStatus.PARTIALLY_FAILED
