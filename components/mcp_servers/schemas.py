"""Input and read schemas of MCP server definitions.

Secrets are ``SecretStr``/``Secret`` so they are masked in ``repr`` and
dumps, and every schema hides input in its error string. ``errors()`` still
carries raw input: answer validation failures with
``utils.redacted_errors`` (see design §1 of ``add-mcp-server-model``).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    Secret,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from components.core.utils import reject_nul
from components.mcp_servers.enums import (
    McpAuthType,
    McpTestFailureKind,
    McpTransport,
)
from components.mcp_servers.utils import (
    ALWAYS_RESERVED_HEADERS,
    HEADER_NAME_PATTERN,
    NAME_MAX,
    URL_MAX,
    check_name_key_length,
    reject_line_breaks,
    validate_server_args,
)

SECRET_MAX = 4096
_ALLOWED_SCHEMES = frozenset({"http", "https"})

_INPUT_CONFIG = ConfigDict(
    extra="forbid", frozen=True, hide_input_in_errors=True
)

NameStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_MAX),
    AfterValidator(reject_nul),
    AfterValidator(check_name_key_length),
]
SecretValue = Annotated[SecretStr, Field(min_length=1, max_length=SECRET_MAX)]


def _check_url(value: str) -> str:
    # Messages never quote the URL: it may carry credentials or tokens.
    if len(value) > URL_MAX:
        raise ValueError(f"url must be at most {URL_MAX} characters")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise ValueError(
            "url must not contain whitespace or control characters"
        )
    try:
        parts = urlsplit(value)
        port_ok = parts.port is None or parts.port > 0
    except ValueError:
        raise ValueError("url is not a valid URL") from None
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise ValueError("url must use http or https")
    if not parts.hostname:
        raise ValueError("url must include a host")
    if "@" in parts.netloc:
        raise ValueError("url must not contain user information")
    if parts.fragment or "#" in value:
        raise ValueError("url must not contain a fragment")
    if not port_ok:
        raise ValueError("url has an invalid port")
    return value


UrlStr = Annotated[str, AfterValidator(_check_url)]


def _secret_without_line_breaks(value: SecretStr) -> SecretStr:
    reject_line_breaks(value.get_secret_value(), "secret")
    return value


class NoneAuthSchema(BaseModel):
    model_config = _INPUT_CONFIG
    type: Literal[McpAuthType.NONE] = McpAuthType.NONE


class BearerAuthSchema(BaseModel):
    model_config = _INPUT_CONFIG
    type: Literal[McpAuthType.BEARER]
    secret: SecretValue

    _no_breaks = field_validator("secret")(_secret_without_line_breaks)


class ApiKeyHeaderAuthSchema(BaseModel):
    model_config = _INPUT_CONFIG
    type: Literal[McpAuthType.API_KEY_HEADER]
    header_name: Annotated[
        str,
        StringConstraints(
            min_length=1, max_length=255, pattern=HEADER_NAME_PATTERN
        ),
    ]
    secret: SecretValue

    _no_breaks = field_validator("secret")(_secret_without_line_breaks)

    @field_validator("header_name")
    @classmethod
    def _not_reserved(cls, value: str) -> str:
        if value.lower() in ALWAYS_RESERVED_HEADERS:
            raise ValueError("header_name must not be a reserved header")
        return value


class BasicAuthSchema(BaseModel):
    model_config = _INPUT_CONFIG
    type: Literal[McpAuthType.BASIC]
    username: Annotated[
        str, StringConstraints(min_length=1, max_length=NAME_MAX)
    ]
    password: SecretValue

    _no_breaks = field_validator("password")(_secret_without_line_breaks)

    @field_validator("username")
    @classmethod
    def _valid_username(cls, value: str) -> str:
        reject_line_breaks(value, "username")
        # RFC 7617: the user-id cannot contain a colon.
        if ":" in value:
            raise ValueError("username must not contain ':'")
        return value


AuthSchema = Annotated[
    NoneAuthSchema
    | BearerAuthSchema
    | ApiKeyHeaderAuthSchema
    | BasicAuthSchema,
    Field(discriminator="type"),
]


def auth_header(auth_type: McpAuthType, params: dict[str, Any]) -> str | None:
    """Header the auth type sets, which users must not override."""
    if auth_type in (McpAuthType.BEARER, McpAuthType.BASIC):
        return "authorization"
    if auth_type is McpAuthType.API_KEY_HEADER:
        return str(params["header_name"])
    return None


def auth_params(auth: AuthSchema) -> dict[str, Any]:
    """The non-secret parameters of ``auth`` (stored in plain text)."""
    if isinstance(auth, ApiKeyHeaderAuthSchema):
        return {"header_name": auth.header_name}
    if isinstance(auth, BasicAuthSchema):
        return {"username": auth.username}
    return {}


def auth_secret(auth: AuthSchema) -> str | None:
    if isinstance(auth, BearerAuthSchema | ApiKeyHeaderAuthSchema):
        return auth.secret.get_secret_value()
    if isinstance(auth, BasicAuthSchema):
        return auth.password.get_secret_value()
    return None


SecretArgs = Secret[dict[str, Any]]


class McpServerCreateSchema(BaseModel):
    model_config = _INPUT_CONFIG

    name: NameStr
    url: UrlStr
    transport: McpTransport
    auth: AuthSchema = Field(default_factory=NoneAuthSchema)
    # Not secret: stored in plain text and returned to every reader.
    additional_args: dict[str, Any] = Field(default_factory=dict)
    # Same rules as additional_args, but encrypted and never returned.
    secret_args: SecretArgs = Field(default_factory=lambda: Secret({}))

    @model_validator(mode="after")
    def _args_are_valid(self) -> "McpServerCreateSchema":
        validate_server_args(
            auth_header(self.auth.type, auth_params(self.auth)),
            self.additional_args,
            self.secret_args.get_secret_value(),
        )
        return self


class McpServerUpdateSchema(BaseModel):
    """Partial update: omitted fields keep their value. Credentials change
    only when ``auth`` or ``secret_args`` is given, and a new ``auth`` must
    carry its secret. Cross-field rules are checked by the service against
    the merged result."""

    model_config = _INPUT_CONFIG

    name: NameStr | None = None
    url: UrlStr | None = None
    transport: McpTransport | None = None
    auth: AuthSchema | None = None
    additional_args: dict[str, Any] | None = None
    secret_args: SecretArgs | None = None


class McpServerSchema(BaseModel):
    """Read representation: never holds a secret or a secret_args value."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    name: str
    url: str
    transport: McpTransport
    auth_type: McpAuthType
    auth_params: dict[str, Any]
    additional_args: dict[str, Any]
    has_secret: bool
    secret_args_keys: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class McpServerCredentialsSchema(BaseModel):
    """Decrypted credentials, for the client only; masked in ``repr``."""

    model_config = ConfigDict(frozen=True)

    secret: SecretStr | None = None
    secret_args: SecretArgs = Field(default_factory=lambda: Secret({}))


class CredentialRotationSchema(BaseModel):
    """Outcome of re-encrypting stored credentials under the first key.
    ``unreadable`` lists the definitions no configured key decrypts: their
    secrets must be supplied again (docs/mcp-servers.md, "Lost keys")."""

    model_config = ConfigDict(frozen=True)

    rotated: int = 0
    # Changed by a concurrent update meanwhile; already under the new key.
    skipped: int = 0
    unreadable: list[uuid.UUID] = Field(default_factory=list)


class McpToolInfoSchema(BaseModel):
    """A tool as advertised by the remote server (untrusted text)."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)


class McpServerTestSchema(BaseModel):
    """Outcome of a connection test. ``message`` is a fixed text per kind:
    raw error text may carry URLs or header values and is never returned."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    tools: list[McpToolInfoSchema] = Field(default_factory=list)
    error_kind: McpTestFailureKind | None = None
    message: str | None = None
