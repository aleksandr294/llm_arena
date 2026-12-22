import uuid


class McpServerNotFoundError(Exception):
    def __init__(self, server_id: uuid.UUID) -> None:
        super().__init__(f"MCP server {server_id} not found")
        self.server_id = server_id


class McpServerNameConflictError(Exception):
    """The name is taken in the same scope (organization or external),
    ignoring case."""

    def __init__(self) -> None:
        super().__init__("An MCP server with this name already exists")


class CredentialEncryptionNotConfiguredError(Exception):
    def __init__(self) -> None:
        super().__init__(
            "Credential encryption is not configured "
            "(CREDENTIALS_ENCRYPTION_KEYS); servers with secrets cannot be "
            "stored"
        )


class McpServerInputError(Exception):
    """The merged definition after an update breaks a cross-field rule
    (reserved or duplicate headers). The message never quotes values."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
