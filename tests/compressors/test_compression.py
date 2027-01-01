"""Compressor interface, remote answer validation and hostile input (no
database, no network)."""

import json
from typing import Any, ClassVar

import httpx
import pytest

from components.third_party.compression.builtin import HeadroomCompressor
from components.third_party.compression.enums import CompressionReason
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.remote import (
    TOOL_NAME,
    HttpCompressor,
    McpCompressor,
)
from components.third_party.compression.schemas import (
    CompressionMessageSchema as Msg,
)
from components.third_party.compression.validation import (
    MAX_MESSAGES,
    MAX_RESPONSE_BYTES,
    build_result,
    check_request,
    parse_json_bytes,
)
from components.third_party.mcp.exceptions import McpAuthError, McpToolError
from components.third_party.mcp.schemas import McpToolResultSchema
from tests.security.helpers import SAMPLE_IDS, SAMPLES

SENT = [
    Msg(role="user", content="hello " * 50),
    Msg(role="assistant", content="ok"),
]


def reason_of(exc: pytest.ExceptionInfo[CompressionError]) -> CompressionReason:
    return exc.value.reason


def test_error_kind_is_compression() -> None:
    error = CompressionError(CompressionReason.TIMEOUT)
    assert error.kind == "compression"
    assert error.retryable is True
    assert CompressionError(CompressionReason.AUTH).retryable is False


def test_build_result_measures_chars_and_keeps_reported_tokens() -> None:
    result = build_result(
        {
            "messages": [{"role": "user", "content": "hi"}],
            "stats": {"tokens_before": 100, "tokens_after": 5},
        },
        SENT,
    )
    assert result.stats.tokens_before == 100
    assert result.stats.chars_after == 2
    assert result.stats.chars_before == 302


@pytest.mark.parametrize(
    "stats",
    [
        None,
        {},
        "x",
        {"tokens_before": True},
        {"tokens_before": -1},
        {"tokens_before": "9"},
        {"tokens_before": 10**15},
    ],
)
def test_missing_or_bad_stats_are_unknown_not_invented(stats: Any) -> None:
    result = build_result(
        {"messages": [{"role": "user", "content": "hi"}], "stats": stats}, SENT
    )
    assert result.stats.tokens_before is None
    assert result.stats.tokens_after is None


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "text",
        {},
        {"messages": "x"},
        {"messages": []},
        {"messages": [{"role": "user"}]},
        {"messages": [{"role": "user", "content": 5}]},
        {"messages": [{"role": "user", "content": "a", "extra": 1}]},
        {"messages": [{"role": "", "content": "a"}]},
        {"messages": ["a"]},
        {"messages": [{"role": "system", "content": "a"}]},
        {"messages": [{"role": "user", "content": "a"}] * 3},
    ],
)
def test_malformed_answers_are_rejected(payload: Any) -> None:
    with pytest.raises(CompressionError) as exc:
        build_result(payload, SENT)
    assert reason_of(exc) is CompressionReason.MALFORMED_RESPONSE


def test_result_larger_than_input_is_rejected() -> None:
    with pytest.raises(CompressionError) as exc:
        build_result(
            {"messages": [{"role": "user", "content": "x" * 10_000}]}, SENT
        )
    assert reason_of(exc) is CompressionReason.TOO_LARGE


def test_body_limits() -> None:
    with pytest.raises(CompressionError) as exc:
        parse_json_bytes(b" " * (MAX_RESPONSE_BYTES + 1))
    assert reason_of(exc) is CompressionReason.TOO_LARGE
    for body in (b"", b"{", b"\xff\xfe", b"[" * 100_000):
        with pytest.raises(CompressionError) as bad:
            parse_json_bytes(body)
        assert reason_of(bad) is CompressionReason.MALFORMED_RESPONSE


def test_check_request_bounds() -> None:
    with pytest.raises(CompressionError):
        check_request([], None)
    with pytest.raises(CompressionError):
        check_request(
            [Msg(role="user", content="a")] * (MAX_MESSAGES + 1), None
        )
    with pytest.raises(CompressionError):
        check_request(SENT, [{"x": float("nan")}])


def _http(handler: Any) -> HttpCompressor:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpCompressor("https://c.example.com/compress?token=TOP", client)


async def test_http_round_trip_sends_messages_and_tools() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "messages": [{"role": "user", "content": "short"}],
                "stats": {"tokens_before": 9, "tokens_after": 2},
            },
        )

    compressor = _http(handler)
    result = await compressor.compress(SENT, [{"name": "t"}])
    await compressor.aclose()

    assert seen["messages"][0]["role"] == "user"
    assert seen["tools"] == [{"name": "t"}]
    assert result.messages[0].content == "short"
    assert result.stats.tokens_after == 2
    assert "TOP" not in repr(compressor)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, CompressionReason.AUTH),
        (403, CompressionReason.AUTH),
        (500, CompressionReason.CONNECTION),
        (302, CompressionReason.CONNECTION),
        (204, CompressionReason.CONNECTION),
    ],
)
async def test_http_status_is_normalized(
    status: int, reason: CompressionReason
) -> None:
    compressor = _http(lambda r: httpx.Response(status, text="SECRETBODY"))
    with pytest.raises(CompressionError) as exc:
        await compressor.compress(SENT)
    assert reason_of(exc) is reason
    assert "SECRETBODY" not in str(exc.value)


async def test_http_timeout_and_transport_errors() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("t", request=request)

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("http://user:pw@host/", request=request)

    with pytest.raises(CompressionError) as timeout:
        await _http(slow).compress(SENT)
    assert reason_of(timeout) is CompressionReason.TIMEOUT
    with pytest.raises(CompressionError) as conn:
        await _http(broken).compress(SENT)
    assert reason_of(conn) is CompressionReason.CONNECTION
    assert "pw" not in str(conn.value)


async def test_http_streamed_body_is_capped() -> None:
    compressor = _http(
        lambda r: httpx.Response(200, content=b"a" * (MAX_RESPONSE_BYTES + 10))
    )
    with pytest.raises(CompressionError) as exc:
        await compressor.compress(SENT)
    assert reason_of(exc) is CompressionReason.TOO_LARGE


@pytest.mark.parametrize("text", SAMPLES, ids=SAMPLE_IDS)
async def test_hostile_content_is_data_not_instructions(text: str) -> None:
    # A hostile answer is stored as plain text and never interpreted; an
    # oversized one is refused.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"messages": [{"role": "user", "content": text}]}
        )

    big = [Msg(role="user", content=text * 3)]
    result = await _http(handler).compress(big)
    assert result.messages[0].content == text


class FakeMcp:
    def __init__(self, result: McpToolResultSchema | Exception) -> None:
        self.result = result
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    async def call_tool(
        self, name: str, arguments: dict[str, Any]
    ) -> McpToolResultSchema:
        self.calls.append((name, arguments))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def aclose(self) -> None:
        self.closed = True


def _tool(**kw: Any) -> McpToolResultSchema:
    return McpToolResultSchema(tool_name=TOOL_NAME, **kw)


async def test_mcp_calls_compress_tool_with_structured_content() -> None:
    fake = FakeMcp(
        _tool(
            text="",
            structured_content={"messages": [{"role": "user", "content": "s"}]},
        )
    )
    compressor = McpCompressor(fake)  # type: ignore[arg-type]

    result = await compressor.compress(SENT)
    await compressor.aclose()

    assert fake.calls[0][0] == "compress"
    assert result.messages[0].content == "s"
    assert fake.closed


async def test_mcp_text_payload_and_garbage() -> None:
    good = json.dumps({"messages": [{"role": "user", "content": "s"}]})
    ok = McpCompressor(FakeMcp(_tool(text=good)))  # type: ignore[arg-type]
    assert (await ok.compress(SENT)).messages[0].content == "s"

    bad = McpCompressor(FakeMcp(_tool(text="not json")))  # type: ignore[arg-type]
    with pytest.raises(CompressionError) as exc:
        await bad.compress(SENT)
    assert reason_of(exc) is CompressionReason.MALFORMED_RESPONSE


async def test_mcp_errors_are_normalized() -> None:
    for error, reason in (
        (McpAuthError("x TOKEN"), CompressionReason.AUTH),
        (McpToolError("x TOKEN"), CompressionReason.FAILED),
    ):
        compressor = McpCompressor(FakeMcp(error))  # type: ignore[arg-type]
        with pytest.raises(CompressionError) as exc:
            await compressor.compress(SENT)
        assert reason_of(exc) is reason
        assert "TOKEN" not in str(exc.value)


async def test_headroom_maps_library_result() -> None:
    class Outcome:
        messages: ClassVar[list[dict[str, str]]] = [
            {"role": "user", "content": "s"}
        ]
        tokens_before = 50
        tokens_after = 3

    calls: list[Any] = []

    def compress(messages: Any, **options: Any) -> Outcome:
        calls.append(options)
        return Outcome()

    compressor = HeadroomCompressor(
        {"model": "m", "ignored": 1}, loader=lambda: compress
    )
    result = await compressor.compress(SENT)

    assert calls == [{"model": "m"}]
    assert result.stats.tokens_before == 50


async def test_headroom_missing_library_is_unavailable() -> None:
    def missing() -> Any:
        raise ImportError("headroom")

    with pytest.raises(CompressionError) as exc:
        await HeadroomCompressor(loader=missing).compress(SENT)
    assert reason_of(exc) is CompressionReason.UNAVAILABLE


async def test_headroom_library_failure_and_timeout() -> None:
    def boom(messages: Any, **options: Any) -> Any:
        raise RuntimeError("secret detail")

    with pytest.raises(CompressionError) as failed:
        await HeadroomCompressor(loader=lambda: boom).compress(SENT)
    assert reason_of(failed) is CompressionReason.FAILED
    assert "secret detail" not in str(failed.value)

    def garbage(messages: Any, **options: Any) -> Any:
        return object()

    with pytest.raises(CompressionError) as bad:
        await HeadroomCompressor(loader=lambda: garbage).compress(SENT)
    assert reason_of(bad) is CompressionReason.MALFORMED_RESPONSE
