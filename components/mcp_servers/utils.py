"""Validation of the user-defined argument objects of MCP servers.

``additional_args`` and ``secret_args`` are free-form JSON chosen by the
user. Only ``headers``, ``query_params`` and ``timeout_seconds`` are
interpreted (by the client, later); every other key is stored unchanged. The
values end up in HTTP requests, so line breaks are rejected everywhere to
rule out header injection, and size and depth are bounded before anything
recurses.
"""

import json
import math
import re
from collections.abc import Collection
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ValidationError

NAME_MAX = 255
URL_MAX = 2048
ARGS_MAX_BYTES = 8 * 1024
ARGS_MAX_DEPTH = 5
TIMEOUT_MAX_SECONDS = 120.0
# RFC 9110 token: the characters allowed in an HTTP field name.
HEADER_NAME_PATTERN = r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$"
_HEADER_NAME = re.compile(HEADER_NAME_PATTERN)
_FORBIDDEN_CHARS = ("\x00", "\r", "\n")
# Set by the HTTP client from the request itself; never user-defined.
ALWAYS_RESERVED_HEADERS = frozenset(
    {"host", "content-length", "transfer-encoding", "connection"}
)


def name_key(name: str) -> str:
    """Case-insensitive uniqueness key of a server name. ``casefold`` is
    full case folding (``Straße`` equals ``STRASSE``); it can lengthen a
    string, so names are validated on the length of this key."""
    return name.casefold()


def check_name_key_length(name: str) -> str:
    if len(name_key(name)) > NAME_MAX:
        raise ValueError(
            f"name must be at most {NAME_MAX} characters after case folding"
        )
    return name


def is_header_name(value: str) -> bool:
    return _HEADER_NAME.fullmatch(value) is not None


def reject_line_breaks(value: str, what: str) -> str:
    """Reject NUL, CR and LF; the message never quotes ``value``."""
    if any(char in value for char in _FORBIDDEN_CHARS):
        raise ValueError(f"{what} must not contain NUL or line breaks")
    return value


def _check_bounds(value: dict[str, Any], field: str) -> None:
    # Depth first and iteratively, so hostile nesting cannot exhaust the
    # stack in the walk below or in json.dumps.
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            children: list[Any] = list(item.values())
        elif isinstance(item, list):
            children = item
        else:
            continue
        if depth > ARGS_MAX_DEPTH:
            raise ValueError(
                f"{field} must be nested at most {ARGS_MAX_DEPTH} levels deep"
            )
        stack.extend((child, depth + 1) for child in children)
    try:
        size = len(json.dumps(value, allow_nan=False).encode())
    except ValueError:
        raise ValueError(f"{field} must not contain NaN or Infinity") from None
    if size > ARGS_MAX_BYTES:
        raise ValueError(
            f"{field} must be at most {ARGS_MAX_BYTES} bytes as JSON"
        )


def _check_strings(value: Any, field: str) -> None:
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            reject_line_breaks(item, f"{field} values")
        elif isinstance(item, dict):
            for key, child in item.items():
                reject_line_breaks(str(key), f"{field} keys")
                stack.append(child)
        elif isinstance(item, list):
            stack.extend(item)


def _flat_str_map(value: Any, what: str) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and k and isinstance(v, str)
        for k, v in value.items()
    ):
        raise ValueError(f"{what} must map non-empty strings to strings")
    return value


def header_names(args: dict[str, Any]) -> set[str]:
    """Lowercased names under ``headers`` (after ``validate_args``)."""
    headers = args.get("headers")
    return (
        {name.lower() for name in headers}
        if isinstance(headers, dict)
        else set()
    )


def validate_args(
    value: dict[str, Any], *, field: str, reserved: Collection[str]
) -> dict[str, Any]:
    """Validate one argument object; ``reserved`` holds lowercase header
    names the user must not set. Returns ``value`` unchanged."""
    _check_bounds(value, field)
    _check_strings(value, field)
    if "headers" in value:
        headers = _flat_str_map(value["headers"], f"{field}.headers")
        for name in headers:
            if not is_header_name(name):
                raise ValueError(f"{field}.headers has an invalid header name")
            if name.lower() in reserved:
                raise ValueError(
                    f"{field}.headers must not set the reserved header "
                    f"{name.lower()!r}"
                )
    if "query_params" in value:
        _flat_str_map(value["query_params"], f"{field}.query_params")
    if "timeout_seconds" in value:
        timeout = value["timeout_seconds"]
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, int | float)
            or not math.isfinite(timeout)
            or not 0 < timeout <= TIMEOUT_MAX_SECONDS
        ):
            raise ValueError(
                f"{field}.timeout_seconds must be a number greater than 0 and "
                f"at most {TIMEOUT_MAX_SECONDS:g}"
            )
    return value


def validate_server_args(
    auth_header: str | None,
    additional_args: dict[str, Any],
    secret_args: dict[str, Any],
) -> None:
    """Validate both argument objects of one server together: the header
    set by the auth type is reserved in both, and no header name may appear
    in both (which one wins would otherwise be undefined)."""
    reserved = set(ALWAYS_RESERVED_HEADERS)
    if auth_header is not None:
        reserved.add(auth_header.lower())
    validate_args(additional_args, field="additional_args", reserved=reserved)
    validate_args(secret_args, field="secret_args", reserved=reserved)
    if header_names(additional_args) & header_names(secret_args):
        raise ValueError(
            "a header must not be set in both additional_args and secret_args"
        )


def redacted_errors(exc: ValidationError) -> list[dict[str, Any]]:
    """``exc.errors()`` without ``input``, ``ctx`` and ``url``: pydantic
    keeps the raw input there even with ``hide_input_in_errors``, and for a
    model-level error that input is the whole request, secrets included."""
    return [
        {"type": e["type"], "loc": e["loc"], "msg": e["msg"]}
        for e in exc.errors(
            include_url=False, include_context=False, include_input=False
        )
    ]


def with_query(url: str, params: dict[str, str]) -> str:
    if not params:
        return url
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True) + list(
        params.items()
    )
    return urlunsplit(parts._replace(query=urlencode(query)))
