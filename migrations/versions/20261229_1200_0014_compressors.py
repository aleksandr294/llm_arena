"""create the compressors table

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-29 12:00:00.000000

Context compressor definitions (builtin library or remote service), owned by
one organization or external (``organization_id`` NULL). Credentials are
stored only as one encrypted token. New table only: no existing data
changes; downgrade drops the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _jsonb(name: str, default: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text(default),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "compressors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("name_lower", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("builtin_name", sa.String(length=32), nullable=True),
        sa.Column("protocol", sa.String(length=16), nullable=True),
        sa.Column("transport", sa.String(length=32), nullable=True),
        sa.Column("url", sa.String(length=2048), nullable=True),
        sa.Column("auth_type", sa.String(length=32), nullable=False),
        _jsonb("auth_params", "'{}'::jsonb"),
        _jsonb("additional_args", "'{}'::jsonb"),
        sa.Column("encrypted_credentials", sa.Text(), nullable=True),
        sa.Column(
            "has_secret",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        _jsonb("secret_args_keys", "'[]'::jsonb"),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_compressors_org_name",
        "compressors",
        ["organization_id", "name_lower"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NOT NULL"),
    )
    op.create_index(
        "uq_compressors_external_name",
        "compressors",
        ["name_lower"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NULL"),
    )
    op.create_index(
        "ix_compressors_organization_id", "compressors", ["organization_id"]
    )
    op.create_index("ix_compressors_owner_id", "compressors", ["owner_id"])


def downgrade() -> None:
    op.drop_table("compressors")
