"""Sanitizing and bounds of the stored tool-call trace (pure, no I/O)."""

import json

from components.experiments.constants import (
    ARGUMENTS_PREVIEW_KEY,
    MAX_STORED_TOOL_ARGUMENTS_CHARS,
    MAX_STORED_TOOL_OUTPUT_CHARS,
    TOOL_NAME_MAX,
    TOOL_OUTPUT_TRUNCATION_MARKER,
)
from components.experiments.utils import (
    bound_tool_arguments,
    bound_tool_name,
    bound_tool_output,
    sanitize_text,
)


def test_sanitize_text_drops_nul_and_lone_surrogates() -> None:
    assert sanitize_text("a\x00b\ud800c") == "ab�c"
    assert sanitize_text("é中\U0001f600") == "é中\U0001f600"


def test_output_within_limit_is_unchanged() -> None:
    text = "y" * MAX_STORED_TOOL_OUTPUT_CHARS
    assert bound_tool_output(text) == (text, False)


def test_long_output_is_cut_with_marker() -> None:
    text, cut = bound_tool_output("y" * (MAX_STORED_TOOL_OUTPUT_CHARS + 1))
    assert cut
    assert len(text) == MAX_STORED_TOOL_OUTPUT_CHARS
    assert text.endswith(TOOL_OUTPUT_TRUNCATION_MARKER)


def test_tool_name_is_sanitized_and_fits_the_column() -> None:
    assert bound_tool_name("a\x00b") == "ab"
    assert len(bound_tool_name("n" * 1000)) == TOOL_NAME_MAX


def test_arguments_keys_and_values_are_sanitized() -> None:
    args, cut = bound_tool_arguments(
        {"k\x00": ["v\x00", {"\ud800": "x"}], "n": 1, "f": 1.5, "b": None}
    )
    assert not cut
    assert args == {"k": ["v", {"�": "x"}], "n": 1, "f": 1.5, "b": None}


def test_large_arguments_become_a_bounded_preview() -> None:
    args, cut = bound_tool_arguments(
        {"q": "z" * (MAX_STORED_TOOL_ARGUMENTS_CHARS * 2)}
    )
    assert cut
    assert list(args) == [ARGUMENTS_PREVIEW_KEY]
    preview = args[ARGUMENTS_PREVIEW_KEY]
    assert len(preview) == MAX_STORED_TOOL_ARGUMENTS_CHARS
    assert preview.startswith('{"q": "zzz')


def test_unencodable_arguments_are_replaced() -> None:
    args, cut = bound_tool_arguments({"x": float("nan")})
    assert cut
    assert ARGUMENTS_PREVIEW_KEY in args
    deep: dict[str, object] = {}
    node = deep
    for _ in range(100_000):
        child: dict[str, object] = {}
        node["a"] = child
        node = child
    args, cut = bound_tool_arguments(deep)
    assert cut
    json.dumps(args)  # always storable
