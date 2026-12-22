from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from components.core.utils import reject_nul
from components.third_party.llm.enums import ProviderName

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


class LLMRequestSchema(BaseModel):
    """Single-turn text request. Omitted optional values are not sent, so
    provider defaults apply."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    system_prompt: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: float = Field(default=60.0, gt=0)


class LLMUsageSchema(BaseModel):
    """Token counts as reported by the provider; ``None`` means unknown."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class LLMResponseSchema(BaseModel):
    text: str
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
