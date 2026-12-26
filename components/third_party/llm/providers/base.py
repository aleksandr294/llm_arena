from abc import ABC, abstractmethod

from components.third_party.llm.enums import ProviderName
from components.third_party.llm.exceptions import ToolCallingNotSupportedError
from components.third_party.llm.schemas import (
    LLMRequestSchema,
    LLMResponseSchema,
)


class BaseLLMProvider(ABC):
    name: ProviderName

    @abstractmethod
    async def generate(self, request: LLMRequestSchema) -> LLMResponseSchema:
        """Send the request; raise ``LLMProviderError`` on any failure."""

    def supports_tools(self, model: str) -> bool:
        """Whether ``model`` can do tool calling; adapters opt in."""
        return False

    def ensure_tools_supported(self, request: LLMRequestSchema) -> None:
        """Raise ``ToolCallingNotSupportedError`` when the request carries
        tools but the provider/model cannot use them."""
        if request.tools and not self.supports_tools(request.model):
            raise ToolCallingNotSupportedError(self.name, request.model)

    async def aclose(self) -> None:
        """Release the HTTP client; the default has nothing to release."""
        return None
