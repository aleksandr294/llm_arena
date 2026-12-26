from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from components.third_party.llm.enums import LLMErrorKind, LLMMessageRole
from components.third_party.llm.exceptions import (
    LLMProviderError,
    ToolCallingNotSupportedError,
)
from components.third_party.llm.providers.anthropic import AnthropicProvider
from components.third_party.llm.providers.openai import OpenAIProvider
from components.third_party.llm.schemas import (
    LLMMessageSchema,
    LLMRequestSchema,
    LLMToolCallSchema,
    LLMToolSchema,
)

TOOL = LLMToolSchema(
    name="search",
    description="d",
    input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
)
CALL = LLMToolCallSchema(id="c1", name="search", arguments={"q": "x"})
HISTORY = (
    LLMMessageSchema(role=LLMMessageRole.ASSISTANT, tool_calls=(CALL,)),
    LLMMessageSchema(
        role=LLMMessageRole.TOOL, content="res", tool_call_id="c1"
    ),
)


def _request(model: str, **kw: Any) -> LLMRequestSchema:
    return LLMRequestSchema(model=model, prompt="p", tools=(TOOL,), **kw)


def _openai(message: Any) -> Any:
    completion = SimpleNamespace(
        model="m",
        choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
        usage=None,
    )
    create = AsyncMock(return_value=completion)
    client = MagicMock()
    client.chat.completions.create = create
    return OpenAIProvider(client=client), create


def _oa_call(
    call_id: Any = "c1", name: Any = "search", args: Any = '{"q": "x"}'
) -> Any:
    return SimpleNamespace(
        id=call_id, function=SimpleNamespace(name=name, arguments=args)
    )


def _anthropic(blocks: list[Any]) -> Any:
    message = SimpleNamespace(
        model="m", content=blocks, stop_reason="tool_use", usage=None
    )
    create = AsyncMock(return_value=message)
    client = MagicMock()
    client.messages.create = create
    return AnthropicProvider(client=client), create


def _tool_use(**kw: Any) -> Any:
    fields: dict[str, Any] = {
        "type": "tool_use",
        "id": "c1",
        "name": "search",
        "input": {"q": "x"},
    }
    fields.update(kw)
    return SimpleNamespace(**fields)


def test_message_validation() -> None:
    with pytest.raises(ValidationError):
        LLMMessageSchema(role=LLMMessageRole.TOOL, content="x")
    with pytest.raises(ValidationError):
        LLMMessageSchema(role=LLMMessageRole.USER, tool_calls=(CALL,))
    with pytest.raises(ValidationError):
        LLMRequestSchema(model="m", prompt="p", messages=HISTORY)


async def test_openai_maps_request_and_response() -> None:
    provider, create = _openai(
        SimpleNamespace(content=None, tool_calls=[_oa_call()])
    )
    response = await provider.generate(_request("gpt-4o", messages=HISTORY))
    assert response.text == ""
    assert response.tool_calls == (CALL,)
    kwargs = create.call_args.kwargs
    assert kwargs["tools"][0]["function"]["name"] == "search"
    assert kwargs["tools"][0]["function"]["parameters"] == TOOL.input_schema
    assistant, tool = kwargs["messages"][1:]
    assert assistant["tool_calls"][0]["function"]["arguments"] == '{"q": "x"}'
    assert tool == {"role": "tool", "tool_call_id": "c1", "content": "res"}


@pytest.mark.parametrize(
    "call",
    [
        _oa_call(args="{not json"),
        _oa_call(args="[1]"),
        _oa_call(call_id=""),
        _oa_call(name=None),
    ],
)
async def test_openai_malformed_tool_calls(call: Any) -> None:
    provider, _ = _openai(SimpleNamespace(content="hi", tool_calls=[call]))
    with pytest.raises(LLMProviderError) as err:
        await provider.generate(_request("gpt-4o"))
    assert err.value.kind == LLMErrorKind.MALFORMED_RESPONSE


async def test_openai_streamed_tool_calls() -> None:
    def chunk(delta: Any, finish: str | None = None) -> Any:
        return SimpleNamespace(
            model="m",
            usage=None,
            choices=[SimpleNamespace(delta=delta, finish_reason=finish)],
        )

    def delta(**kw: Any) -> Any:
        return SimpleNamespace(content=None, **kw)

    chunks = [
        chunk(
            delta(
                tool_calls=[
                    SimpleNamespace(
                        index=0,
                        id="c1",
                        function=SimpleNamespace(
                            name="search", arguments='{"q":'
                        ),
                    )
                ]
            )
        ),
        chunk(
            delta(
                tool_calls=[
                    SimpleNamespace(
                        index=0,
                        id=None,
                        function=SimpleNamespace(name=None, arguments='"x"}'),
                    )
                ]
            ),
            "tool_calls",
        ),
    ]

    class Stream:
        response = None

        async def __aenter__(self) -> "Stream":
            return self

        async def __aexit__(self, *a: Any) -> None:
            return None

        def __aiter__(self) -> Any:
            async def gen() -> Any:
                for c in chunks:
                    yield c

            return gen()

    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=Stream())
    provider = OpenAIProvider(client=client, measure_ttft=True)
    response = await provider.generate(_request("gpt-4o"))
    assert response.tool_calls == (CALL,)


async def test_anthropic_maps_request_and_response() -> None:
    provider, create = _anthropic([_tool_use()])
    second = LLMMessageSchema(
        role=LLMMessageRole.TOOL, content="r2", tool_call_id="c2"
    )
    history = (*HISTORY, second)
    response = await provider.generate(
        _request("claude-sonnet-4", messages=history)
    )
    assert response.tool_calls == (CALL,)
    assert response.text == ""
    kwargs = create.call_args.kwargs
    assert kwargs["tools"] == [
        {
            "name": "search",
            "description": "d",
            "input_schema": TOOL.input_schema,
        }
    ]
    msgs = kwargs["messages"]
    assert msgs[1]["content"][0]["type"] == "tool_use"
    # Both tool results share one user turn.
    assert len(msgs) == 3
    assert [b["tool_use_id"] for b in msgs[2]["content"]] == ["c1", "c2"]


@pytest.mark.parametrize(
    "block",
    [
        _tool_use(input="nope"),
        _tool_use(id=None),
        _tool_use(name=""),
    ],
)
async def test_anthropic_malformed_tool_calls(block: Any) -> None:
    provider, _ = _anthropic([block])
    with pytest.raises(LLMProviderError) as err:
        await provider.generate(_request("claude-sonnet-4"))
    assert err.value.kind == LLMErrorKind.MALFORMED_RESPONSE


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        (OpenAIProvider(api_key="k"), "o1-mini"),
        (AnthropicProvider(api_key="k"), "claude-2.1"),
    ],
)
async def test_unsupported_model_raises_before_sdk_call(
    provider: Any, model: str
) -> None:
    with pytest.raises(ToolCallingNotSupportedError):
        await provider.generate(_request(model))
