import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from components.core.database import Base
from components.mcp_servers.enums import McpAuthType
from components.mcp_servers.utils import NAME_MAX, URL_MAX

# The foreign keys below need these tables in the metadata.
from components.organizations import models as _organizations  # noqa: F401
from components.users import models as _users  # noqa: F401


class Compressor(Base):
    """A context compressor: an in-process library (``builtin``) or an
    external service (``remote``). Remote credentials are stored like those
    of an MCP server: one encrypted token, described by ``has_secret`` and
    ``secret_args_keys``."""

    __tablename__ = "compressors"
    __table_args__ = (
        Index(
            "uq_compressors_org_name",
            "organization_id",
            "name_lower",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL"),
        ),
        Index(
            "uq_compressors_external_name",
            "name_lower",
            unique=True,
            postgresql_where=text("organization_id IS NULL"),
        ),
        Index("ix_compressors_organization_id", "organization_id"),
        Index("ix_compressors_owner_id", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # NULL: external compressor, managed by superadmins.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), default=None
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), default=None
    )
    name: Mapped[str] = mapped_column(String(255))
    name_lower: Mapped[str] = mapped_column(String(NAME_MAX))
    # Lowercase CompressorKind / BuiltinCompressor / CompressorProtocol /
    # McpTransport values; varchar, not PG enums.
    kind: Mapped[str] = mapped_column(String(16))
    builtin_name: Mapped[str | None] = mapped_column(String(32), default=None)
    protocol: Mapped[str | None] = mapped_column(String(16), default=None)
    transport: Mapped[str | None] = mapped_column(String(32), default=None)
    url: Mapped[str | None] = mapped_column(String(URL_MAX), default=None)
    auth_type: Mapped[str] = mapped_column(
        String(32), default=McpAuthType.NONE.value
    )
    auth_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # Not secret. For builtin: the library options.
    additional_args: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    encrypted_credentials: Mapped[str | None] = mapped_column(
        Text, default=None
    )
    has_secret: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    secret_args_keys: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
