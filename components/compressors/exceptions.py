import uuid


class CompressorNotFoundError(Exception):
    def __init__(self, compressor_id: uuid.UUID) -> None:
        super().__init__(f"Compressor {compressor_id} not found")
        self.compressor_id = compressor_id


class CompressorNameConflictError(Exception):
    """The name is taken in the same scope, ignoring case."""

    def __init__(self) -> None:
        super().__init__("A compressor with this name already exists")


class CompressorInputError(Exception):
    """The merged definition breaks a cross-field rule. The message never
    quotes values."""


class CompressorAccessDeniedError(Exception):
    def __init__(self) -> None:
        super().__init__("Only a superadmin may change an external compressor")
