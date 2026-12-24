from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from components.core.utils import reject_nul
from components.third_party.llm.enums import LLMMessageRole, ProviderName

# 200 matches the judge model; it fits the String(255) column.
ModelNameStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=200),
    AfterValidator(reject_nul),
]


class ModelTargetSchema(BaseModel):
    """Provider and model chosen by the caller's run configuration."""

    model_config = ConfigDict(frozen=True)

    provider: ProviderName
    model: ModelNameStr


class LLMToolSchema(BaseModel):
    """Provider-neutral tool definition; ``input_schema`` is JSON Schema."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    description: str = ""
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}}
    )


class LLMToolCallSchema(BaseModel):
    """A tool invocation requested by the model."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMMessageSchema(BaseModel):
    """A conversation turn after the initial prompt: an assistant turn
    (optionally with tool calls) or a tool result."""

    model_config = ConfigDict(frozen=True)

    role: LLMMessageRole
    content: str = ""
    tool_calls: tuple[LLMToolCallSchema, ...] = ()
    tool_call_id: str | None = None

    @model_validator(mode="after")
    def _check_role_fields(self) -> Self:
        if self.tool_calls and self.role != LLMMessageRole.ASSISTANT:
            raise ValueError("only assistant messages may have tool_calls")
        if self.role == LLMMessageRole.TOOL and not self.tool_call_id:
            raise ValueError("tool messages require tool_call_id")
        if self.role != LLMMessageRole.TOOL and self.tool_call_id:
            raise ValueError("only tool messages may have tool_call_id")
        if (
            self.role != LLMMessageRole.ASSISTANT or not self.tool_calls
        ) and not self.content:
            raise ValueError("message content must not be empty")
        return self


class LLMRequestSchema(BaseModel):
    """Text request. Omitted optional values are not sent, so provider
    defaults apply. ``prompt`` is the first user turn; ``messages`` continue
    the conversation (tool-calling history) and ``tools`` are offered to
    the model."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    system_prompt: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: float = Field(default=60.0, gt=0)
    tools: tuple[LLMToolSchema, ...] = ()
    messages: tuple[LLMMessageSchema, ...] = ()

    @model_validator(mode="after")
    def _check_tools(self) -> Self:
        names = [tool.name for tool in self.tools]
        if len(set(names)) != len(names):
            raise ValueError("tool names must be unique")
        if not self.tools and any(
            m.tool_calls or m.role == LLMMessageRole.TOOL for m in self.messages
        ):
            raise ValueError("tool messages require tools")
        return self


class LLMUsageSchema(BaseModel):
    """Token counts as reported by the provider; ``None`` means unknown."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMResponseSchema(BaseModel):
    # May be empty when the model answered only with tool calls.
    text: str
    tool_calls: tuple[LLMToolCallSchema, ...] = ()
    provider: ProviderName
    requested_model: str
    reported_model: str | None = None
    finish_reason: str | None = None
    provider_request_id: str | None = None
    usage: LLMUsageSchema = Field(default_factory=LLMUsageSchema)
    # Value actually sent to the provider; None when none was sent.
    effective_max_tokens: int | None = None
    # Measured by the platform around the SDK call.
    latency_ms: float = Field(ge=0)
    # Elapsed time to the first non-empty text chunk; only set when the
    # adapter streams (LLM_MEASURE_TTFT). Same clock as latency_ms.
    time_to_first_token_ms: float | None = Field(default=None, ge=0)
