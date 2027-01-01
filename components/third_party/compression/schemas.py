from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CompressionMessageSchema(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str = Field(min_length=1, max_length=32)
    content: str


class CompressionStatsSchema(BaseModel):
    """``tokens_*`` are values reported by the compressor; None means
    unknown, never an estimate. ``chars_*`` are measured by the platform."""

    model_config = ConfigDict(frozen=True)

    tokens_before: int | None = Field(default=None, ge=0)
    tokens_after: int | None = Field(default=None, ge=0)
    chars_before: int = Field(ge=0)
    chars_after: int = Field(ge=0)


class CompressionResultSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    messages: list[CompressionMessageSchema]
    stats: CompressionStatsSchema


# Tool definitions are passed through as JSON.
ToolDefinition = dict[str, Any]
