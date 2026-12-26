"""add test_cases.expected_tool_calls

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-26 12:00:00.000000

Tool calls a model is expected to make for a case (MCP evaluators). Nullable
column: existing rows keep NULL (no expectation); downgrade drops it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "test_cases",
        sa.Column(
            "expected_tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("test_cases", "expected_tool_calls")
