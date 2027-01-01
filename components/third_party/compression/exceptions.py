from components.third_party.compression.enums import CompressionReason

ERROR_KIND = "compression"

RETRYABLE_REASONS: frozenset[CompressionReason] = frozenset(
    {CompressionReason.CONNECTION, CompressionReason.TIMEOUT}
)


class CompressionError(Exception):
    """Normalized compression failure (``kind`` is ``compression``).
    Messages are fixed text: they never carry URLs, header values or message
    content, which may be secret."""

    kind = ERROR_KIND

    def __init__(self, reason: CompressionReason, message: str = "") -> None:
        self.reason = reason
        self.retryable = reason in RETRYABLE_REASONS
        super().__init__(
            f"compression: {reason.value}: {message or reason.value}"
        )
