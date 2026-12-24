from collections.abc import Callable, Mapping, Sequence

from pydantic import SecretStr

from components.core.config import SettingsSchema
from components.third_party.llm.enums import ProviderName
from components.third_party.llm.exceptions import (
    ProviderNotConfiguredError,
    UnsupportedProviderError,
)
from components.third_party.llm.providers.anthropic import AnthropicProvider
from components.third_party.llm.providers.base import BaseLLMProvider
from components.third_party.llm.providers.openai import OpenAIProvider
from components.third_party.llm.schemas import (
    LLMMessageSchema,
    LLMRequestSchema,
    LLMResponseSchema,
    LLMToolSchema,
    ModelTargetSchema,
)

ProviderFactory = tuple[str, Callable[[str], BaseLLMProvider]]
# provider -> (settings attribute holding the key, adapter factory)
ProviderFactories = Mapping[ProviderName, ProviderFactory]


def default_provider_factories(
    measure_ttft: bool = False,
) -> ProviderFactories:
    return {
        ProviderName.OPENAI: (
            "openai_api_key",
            lambda key: OpenAIProvider(api_key=key, measure_ttft=measure_ttft),
        ),
        ProviderName.ANTHROPIC: (
            "anthropic_api_key",
            lambda key: AnthropicProvider(
                api_key=key, measure_ttft=measure_ttft
            ),
        ),
    }


class LLMService:
    """Selects a provider adapter from a ``ModelTargetSchema``. Adapters are
    created lazily and cached on the instance; there is no shared state
    between instances."""

    def __init__(
        self,
        settings: SettingsSchema,
        provider_factories: ProviderFactories | None = None,
    ) -> None:
        self._settings = settings
        self._factories = (
            default_provider_factories(measure_ttft=settings.llm_measure_ttft)
            if provider_factories is None
            else provider_factories
        )
        self._providers: dict[ProviderName, BaseLLMProvider] = {}

    def _get_provider(self, name: ProviderName) -> BaseLLMProvider:
        provider = self._providers.get(name)
        if provider is not None:
            return provider
        entry = self._factories.get(name)
        if entry is None:
            raise UnsupportedProviderError(f"Unsupported provider: {name!s}")
        setting, factory = entry
        secret: SecretStr | None = getattr(self._settings, setting)
        key = secret.get_secret_value().strip() if secret else ""
        if not key:
            raise ProviderNotConfiguredError(name, setting.upper())
        provider = factory(key)
        self._providers[name] = provider
        return provider

    async def aclose(self) -> None:
        """Close the HTTP clients of the adapters created so far."""
        providers = list(self._providers.values())
        self._providers.clear()
        for provider in providers:
            await provider.aclose()

    def ensure_provider_ready(self, name: ProviderName) -> None:
        """Raise ``ProviderNotConfiguredError`` (or
        ``UnsupportedProviderError``) unless the provider can be used.
        Makes no network call."""
        self._get_provider(name)

    async def generate(
        self,
        target: ModelTargetSchema,
        prompt: str,
        *,
        system_prompt: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout_seconds: float = 60.0,
        tools: Sequence[LLMToolSchema] = (),
        messages: Sequence[LLMMessageSchema] = (),
    ) -> LLMResponseSchema:
        """Run one request against ``target``. The model comes only from the
        target. Raises ``LLMProviderError`` on provider failures and
        ``ToolCallingNotSupportedError`` when ``tools`` are given for a
        provider/model without tool calling."""
        provider = self._get_provider(target.provider)
        request = LLMRequestSchema(
            model=target.model,
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            tools=tuple(tools),
            messages=tuple(messages),
        )
        return await provider.generate(request)
