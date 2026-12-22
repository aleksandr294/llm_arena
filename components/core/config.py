from functools import lru_cache
from typing import Final, Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholder shipped in .env.example; must never be accepted as a real key.
JWT_SECRET_PLACEHOLDER: Final = (
    "change-me-generate-a-random-secret-key"  # noqa: S105 - rejected placeholder, not a real secret
)
JWT_SECRET_MIN_LENGTH: Final = 32
ADMIN_SECRET_MIN_LENGTH: Final = 32
DEFAULT_MAX_STORED_RESPONSE_CHARS: Final = 1_000_000
DEFAULT_MAX_REQUEST_BODY_BYTES: Final = 2 * 1024 * 1024
DEFAULT_MAX_CASES_PER_DATASET: Final = 10_000
JWT_ACCESS_TTL_MAX_SECONDS: Final = 86_400
JWT_REFRESH_TTL_MAX_SECONDS: Final = 7_776_000
# Catches obviously weak secrets (one repeated character, short cycles); it
# is not an entropy estimate.
SECRET_MIN_DISTINCT_CHARS: Final = 12
DATABASE_URL_PREFIX: Final = "postgresql+asyncpg://"
RABBITMQ_URL_PREFIXES: Final = ("amqp://", "amqps://")


def _require_entropy(value: str, name: str) -> None:
    # Messages name the setting but never echo the value.
    if len(set(value)) < SECRET_MIN_DISTINCT_CHARS:
        raise ValueError(
            f"{name} must contain at least {SECRET_MIN_DISTINCT_CHARS} "
            "distinct characters"
        )


class SettingsSchema(BaseSettings):
    """Environment-based settings. Secrets are ``SecretStr`` so they are
    masked in ``repr`` and serialized output."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Loopback by default; containers set API_HOST=0.0.0.0 explicitly.
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    health_check_timeout_seconds: float = Field(default=2.0, gt=0)
    # Passed to the root logger; the handler is JSON regardless of level.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Serves task and model-call metrics in the worker process; bound to
    # loopback like the other infra ports.
    worker_metrics_port: int = Field(default=9100, ge=1, le=65535)

    database_url: SecretStr
    rabbitmq_url: SecretStr

    # Signs JWTs (HS256). Required; rotating it invalidates all sessions.
    jwt_secret_key: SecretStr
    jwt_access_ttl_seconds: int = Field(
        default=900, ge=1, le=JWT_ACCESS_TTL_MAX_SECONDS
    )
    jwt_refresh_ttl_seconds: int = Field(
        default=604800, ge=1, le=JWT_REFRESH_TTL_MAX_SECONDS
    )
    jwt_issuer: str = Field(default="llm-arena", min_length=1)

    # Admin panel (fastadmin). Blank means unset and the panel is not
    # mounted. Signs the panel's own session cookie, separate from the JWTs.
    admin_secret_key: SecretStr | None = None
    # Set false only for local plain-HTTP development.
    admin_session_cookie_secure: bool = True
    # Lifetime of a panel session. Signing out only clears the browser
    # cookie; the signed value itself stays valid until this expires.
    admin_session_ttl_seconds: int = Field(default=28800, ge=60)

    # Serves Swagger UI, ReDoc and the OpenAPI schema when true; off unless
    # explicitly enabled.
    api_docs_enabled: bool = False

    # Most test cases one dataset may hold; adding more answers 409.
    max_cases_per_dataset: int = Field(
        default=DEFAULT_MAX_CASES_PER_DATASET, ge=1
    )

    # Requests with a larger body are answered 413 before it is read in
    # full (declared and chunked bodies alike).
    max_request_body_bytes: int = Field(
        default=DEFAULT_MAX_REQUEST_BODY_BYTES, ge=1
    )
    # Strict-Transport-Security max-age; 0 leaves the header off. Enable only
    # when the API is served over HTTPS.
    hsts_max_age_seconds: int = Field(default=0, ge=0)

    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # Max simultaneous model requests per provider in one worker process.
    llm_max_concurrency: int = Field(default=4, ge=1)

    # Stream model responses to time the first text chunk (exposed as the
    # model_call_ttft_seconds metric). Off by default: streaming changes how
    # errors and usage reach the adapter.
    llm_measure_ttft: bool = False

    # Longest model response stored per result, marker included, in
    # characters. Longer output is cut and flagged as truncated.
    max_stored_response_chars: int = Field(
        default=DEFAULT_MAX_STORED_RESPONSE_CHARS, ge=1
    )

    # Optional operator-supplied pricing file used to estimate costs. Blank
    # means unset; no prices are shipped.
    pricing_file: str | None = None

    # Comma-separated hosts that may use plain http and resolve to
    # loopback/private addresses when registering MCP servers (development
    # only). Empty by default: MCP URLs must be https to public hosts.
    mcp_dev_http_hosts: str = ""
    # Comma-separated Fernet keys that encrypt stored credentials (MCP
    # servers, compressors). The first encrypts; all of them decrypt, so a
    # new key is prepended to rotate. Blank means unset: then no credential
    # can be stored.
    credentials_encryption_keys: SecretStr | None = None

    @field_validator("jwt_secret_key")
    @classmethod
    def _jwt_secret_is_strong(cls, value: SecretStr) -> SecretStr:
        # Messages name the setting but never echo the value.
        secret = value.get_secret_value()
        if len(secret) < JWT_SECRET_MIN_LENGTH:
            raise ValueError(
                f"jwt_secret_key must be at least {JWT_SECRET_MIN_LENGTH} "
                "characters"
            )
        if secret == JWT_SECRET_PLACEHOLDER:
            raise ValueError(
                "jwt_secret_key must not be the .env.example placeholder"
            )
        _require_entropy(secret, "jwt_secret_key")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url_uses_asyncpg(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(DATABASE_URL_PREFIX):
            raise ValueError(
                f"database_url must start with {DATABASE_URL_PREFIX}"
            )
        return value

    @field_validator("rabbitmq_url")
    @classmethod
    def _rabbitmq_url_is_amqp(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(RABBITMQ_URL_PREFIXES):
            raise ValueError("rabbitmq_url must start with amqp:// or amqps://")
        return value

    @field_validator("admin_secret_key", mode="before")
    @classmethod
    def _blank_admin_secret_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("admin_secret_key")
    @classmethod
    def _admin_secret_is_strong(
        cls, value: SecretStr | None
    ) -> SecretStr | None:
        # Messages name the setting but never echo the value.
        if value is None:
            return None
        secret = value.get_secret_value()
        if len(secret) < ADMIN_SECRET_MIN_LENGTH:
            raise ValueError(
                f"admin_secret_key must be at least {ADMIN_SECRET_MIN_LENGTH} "
                "characters"
            )
        _require_entropy(secret, "admin_secret_key")
        return value

    @model_validator(mode="after")
    def _admin_secret_differs_from_jwt(self) -> "SettingsSchema":
        if (
            self.admin_secret_key is not None
            and self.admin_secret_key.get_secret_value()
            == self.jwt_secret_key.get_secret_value()
        ):
            raise ValueError("admin_secret_key must differ from jwt_secret_key")
        return self

    @field_validator("pricing_file")
    @classmethod
    def _blank_pricing_file_is_unset(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip()

    @field_validator("credentials_encryption_keys", mode="before")
    @classmethod
    def _blank_credential_keys_are_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("credentials_encryption_keys")
    @classmethod
    def _credential_keys_are_valid(
        cls, value: SecretStr | None
    ) -> SecretStr | None:
        # Messages name the setting but never echo a key.
        if value is None:
            return None
        for position, key in enumerate(split_credential_keys(value), start=1):
            try:
                Fernet(key)
            except (ValueError, TypeError):
                raise ValueError(
                    f"credentials_encryption_keys entry {position} is not a "
                    "valid Fernet key"
                ) from None
        return value


def split_credential_keys(value: SecretStr) -> list[str]:
    """The non-empty, stripped entries of the comma-separated key list."""
    keys = [k.strip() for k in value.get_secret_value().split(",")]
    if not all(keys):
        raise ValueError(
            "credentials_encryption_keys must not contain empty entries"
        )
    return keys


@lru_cache
def get_settings() -> SettingsSchema:
    return SettingsSchema()
