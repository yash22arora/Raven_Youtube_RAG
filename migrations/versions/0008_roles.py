"""2g roles: video_speakers.role / role_confidence / role_signal; channel_hosts registry

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("video_speakers", sa.Column("role", sa.String(16), nullable=True))
    op.add_column("video_speakers", sa.Column("role_confidence", sa.Float(), nullable=True))
    op.add_column("video_speakers", sa.Column("role_signal", sa.String(16), nullable=True))
    op.create_table(
        "channel_hosts",
        sa.Column(
            "channel_id",
            sa.Integer(),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "person_id",
            sa.Integer(),
            sa.ForeignKey("people.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.String(16), server_default="host", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("channel_hosts")
    op.drop_column("video_speakers", "role_signal")
    op.drop_column("video_speakers", "role_confidence")
    op.drop_column("video_speakers", "role")
