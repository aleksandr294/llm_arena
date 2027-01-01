"""Input and read schemas of compressor definitions.

Auth, URL, name and secret types are those of MCP servers. Secrets are
masked; answer validation failures with ``mcp_servers.utils.redacted_errors``
semantics (the routes share the redacted 422 handler).
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    Secret,
    model_validator,
)

from components.compressors.enums import (
    CompressorKind,
    CompressorProtocol,
    CompressorTestFailureKind,
)
from components.mcp_servers.enums import McpAuthType, McpTransport
from components.mcp_servers.schemas import (
    AuthSchema,
    NameStr,
    NoneAuthSchema,
    SecretArgs,
    UrlStr,
    auth_header,
    auth_params,
)
from components.mcp_servers.utils import validate_server_args
from components.third_party.compression.enums import BuiltinCompressor
from components.third_party.compression.schemas import CompressionStatsSchema

_INPUT_CONFIG = ConfigDict(
    extra="forbid", frozen=True, hide_input_in_errors=True
)


class CompressorCreateSchema(BaseModel):
    model_config = _INPUT_CONFIG

    name: NameStr
    kind: CompressorKind
    # builtin only
    builtin_name: BuiltinCompressor | None = None
    # remote only
    protocol: CompressorProtocol | None = None
    url: UrlStr | None = None
    # MCP transport, for protocol ``mcp`` only (default streamable_http)
    transport: McpTransport | None = None
    auth: AuthSchema = Field(default_factory=NoneAuthSchema)
    # Not secret. For builtin: the library options.
    additional_args: dict[str, Any] = Field(default_factory=dict)
    secret_args: SecretArgs = Field(default_factory=lambda: Secret({}))

    @model_validator(mode="after")
    def _consistent(self) -> "CompressorCreateSchema":
        secret_args = self.secret_args.get_secret_value()
        if self.kind is CompressorKind.BUILTIN:
            if self.builtin_name is None:
                raise ValueError("builtin_name is required for builtin")
            if (
                self.protocol is not None
                or self.url is not None
                or self.transport is not None
            ):
                raise ValueError(
                    "protocol, url and transport apply to remote only"
                )
            if self.auth.type is not McpAuthType.NONE or secret_args:
                raise ValueError("a builtin compressor has no credentials")
        else:
            if self.builtin_name is not None:
                raise ValueError("builtin_name applies to builtin only")
            if self.url is None or self.protocol is None:
                raise ValueError("url and protocol are required for remote")
            if (
                self.protocol is CompressorProtocol.HTTP
                and self.transport is not None
            ):
                raise ValueError("transport applies to protocol mcp only")
        validate_server_args(
            auth_header(self.auth.type, auth_params(self.auth)),
            self.additional_args,
            secret_args,
        )
        return self


class CompressorUpdateSchema(BaseModel):
    """Partial update; ``kind``, ``builtin_name`` and ``protocol`` are
    fixed. The service checks the merged result."""

    model_config = _INPUT_CONFIG

    name: NameStr | None = None
    url: UrlStr | None = None
    transport: McpTransport | None = None
    auth: AuthSchema | None = None
    additional_args: dict[str, Any] | None = None
    secret_args: SecretArgs | None = None


class CompressorSchema(BaseModel):
    """Read representation: never holds a secret or a secret_args value."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    name: str
    kind: CompressorKind
    builtin_name: BuiltinCompressor | None
    protocol: CompressorProtocol | None
    transport: McpTransport | None
    url: str | None
    auth_type: McpAuthType
    auth_params: dict[str, Any]
    additional_args: dict[str, Any]
    has_secret: bool
    secret_args_keys: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class CompressorTestSchema(BaseModel):
    """Outcome of a test compression of a fixed sample. ``message`` is a
    fixed text per kind; raw error text is never returned."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    stats: CompressionStatsSchema | None = None
    error_kind: CompressorTestFailureKind | None = None
    message: str | None = None
