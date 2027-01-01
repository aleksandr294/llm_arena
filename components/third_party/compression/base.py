from abc import ABC, abstractmethod

from components.third_party.compression.schemas import (
    CompressionMessageSchema,
    CompressionResultSchema,
    ToolDefinition,
)


class BaseContextCompressor(ABC):
    """Shrinks a conversation before it is sent to a provider. It works on
    the messages only (no proxy in front of the provider, so provider keys
    never reach a compressor). Fails only with ``CompressionError``."""

    @abstractmethod
    async def compress(
        self,
        messages: list[CompressionMessageSchema],
        tools: list[ToolDefinition] | None = None,
    ) -> CompressionResultSchema: ...

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        """Release connections; the default has nothing to release."""
