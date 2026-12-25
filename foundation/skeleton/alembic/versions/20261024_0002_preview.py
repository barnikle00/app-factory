"""What preview would have written — expand only.

Revision: 0002_preview
Revises: 0001_foundation

`preview_write` holds each write the app would have made to an outside target while that target's
`preview:<target>` switch is on and its write switch is off (app/core/outside.py). /preview lists it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_preview"
down_revision: str | None = "0001_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "preview_write",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("key", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_preview_write")),
    )
    op.create_index(op.f("ix_preview_write_target"), "preview_write", ["target"])


def downgrade() -> None:
    """No downgrade (ADR 0001)."""
    raise RuntimeError("No downgrade: reverse this with a contract migration (ADR 0001).")
