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

# The foreign keys below need these tables in the metadata even when only
# this module is imported.
from components.organizations import models as _organizations  # noqa: F401
from components.users import models as _users  # noqa: F401


class McpServer(Base):
    """Connection definition of one MCP server. Credentials are stored only
    as one encrypted token; ``has_secret`` and ``secret_args_keys`` describe
    them so reads never decrypt."""

    __tablename__ = "mcp_servers"
    __table_args__ = (
        # Two partial indexes: NULLs are distinct in a composite unique
        # index, so external names would otherwise never collide.
        Index(
            "uq_mcp_servers_org_name",
            "organization_id",
            "name_lower",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL"),
        ),
        Index(
            "uq_mcp_servers_external_name",
            "name_lower",
            unique=True,
            postgresql_where=text("organization_id IS NULL"),
        ),
        Index("ix_mcp_servers_organization_id", "organization_id"),
        Index("ix_mcp_servers_owner_id", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # NULL: external server, not owned by any organization. RESTRICT:
    # organizations and users are deactivated, never deleted.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), default=None
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), default=None
    )
    name: Mapped[str] = mapped_column(String(255))
    # utils.name_key(name) (case folded) for the case-insensitive unique
    # indexes; schemas bound its length to NAME_MAX.
    name_lower: Mapped[str] = mapped_column(String(NAME_MAX))
    url: Mapped[str] = mapped_column(String(URL_MAX))
    # Lowercase McpTransport / McpAuthType values; varchar, not PG enums.
    transport: Mapped[str] = mapped_column(String(32))
    auth_type: Mapped[str] = mapped_column(
        String(32), default=McpAuthType.NONE.value
    )
    # Non-secret auth parameters only (header_name, username).
    auth_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # User-defined and NOT secret: returned to every reader.
    additional_args: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # Fernet token of {"secret": ..., "secret_args": {...}}; NULL when
    # there are no credentials.
    encrypted_credentials: Mapped[str | None] = mapped_column(
        Text, default=None
    )
    has_secret: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Top-level keys of secret_args, so reads can list them.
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
