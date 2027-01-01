"""In-process compression libraries. The set is closed because each entry
needs a dependency; every library is imported lazily so the platform runs
without it, and a missing one is reported as ``unavailable``."""

import asyncio
import importlib
from collections.abc import Callable
from typing import Any

from components.third_party.compression.base import BaseContextCompressor
from components.third_party.compression.enums import (
    BuiltinCompressor,
    CompressionReason,
)
from components.third_party.compression.exceptions import CompressionError
from components.third_party.compression.schemas import (
    CompressionMessageSchema,
    CompressionResultSchema,
    ToolDefinition,
)
from components.third_party.compression.validation import (
    build_result,
    check_request,
)

DEFAULT_TIMEOUT = 30.0
# Options of ``additional_args`` the Headroom adapter understands.
HEADROOM_OPTIONS = frozenset({"model"})


def is_available(name: BuiltinCompressor) -> bool:
    module = {BuiltinCompressor.HEADROOM: "headroom"}[name]
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True


class HeadroomCompressor(BaseContextCompressor):
    """Headroom SDK (PyPI ``headroom-ai``): ``headroom.compress``."""

    def __init__(
        self,
        options: dict[str, Any] | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        loader: Callable[[], Any] | None = None,
    ) -> None:
        self._options = {
            k: v for k, v in (options or {}).items() if k in HEADROOM_OPTIONS
        }
        self._timeout = timeout
        self._loader = loader if loader is not None else self._import

    @staticmethod
    def _import() -> Any:
        import headroom  # type: ignore[import-not-found, unused-ignore]

        return headroom.compress

    async def compress(
        self,
        messages: list[CompressionMessageSchema],
        tools: list[ToolDefinition] | None = None,
    ) -> CompressionResultSchema:
        check_request(messages, tools)
        try:
            compress = self._loader()
        except ImportError:
            raise CompressionError(
                CompressionReason.UNAVAILABLE, "headroom is not installed"
            ) from None
        payload = [m.model_dump() for m in messages]
        try:
            async with asyncio.timeout(self._timeout):
                outcome = await asyncio.to_thread(
                    compress, payload, **self._options
                )
        except TimeoutError:
            raise CompressionError(
                CompressionReason.TIMEOUT, "library did not finish in time"
            ) from None
        except Exception as exc:
            raise CompressionError(
                CompressionReason.FAILED,
                f"library failed ({type(exc).__name__})",
            ) from None
        return build_result(
            {
                "messages": getattr(outcome, "messages", None),
                "stats": {
                    "tokens_before": getattr(outcome, "tokens_before", None),
                    "tokens_after": getattr(outcome, "tokens_after", None),
                },
            },
            messages,
        )


def build_builtin(
    name: BuiltinCompressor, options: dict[str, Any], timeout: float
) -> BaseContextCompressor:
    match name:
        case BuiltinCompressor.HEADROOM:
            return HeadroomCompressor(options, timeout=timeout)
