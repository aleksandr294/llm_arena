from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class McpToolSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    description: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)


class McpToolResultSchema(BaseModel):
    """Result of a tool call. ``text`` is untrusted server output."""

    tool_name: str
    text: str
    is_error: bool = False
    structured_content: dict[str, Any] | None = None
