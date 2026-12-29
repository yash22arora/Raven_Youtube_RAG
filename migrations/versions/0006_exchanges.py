"""exchanges (question + answer, keyed by time) and transcript_chunks.context

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exchanges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "video_id",
            sa.Integer(),
            sa.ForeignKey("videos.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Times only, no link to chunks: re-chunking never breaks an exchange.
        sa.Column("start_seconds", sa.Float(), nullable=False),
        sa.Column("end_seconds", sa.Float(), nullable=False),
        sa.Column("question_start", sa.Float(), nullable=False),
        sa.Column("question_end", sa.Float(), nullable=False),
        sa.Column("asker", sa.Text(), nullable=False),
        sa.Column("answerers", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("kind", sa.String(16), server_default="qa", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_exchanges_video_start", "exchanges", ["video_id", "start_seconds"])
    # Embedded together with the chunk's text, never shown or quoted (turns_v1).
    op.add_column("transcript_chunks", sa.Column("context", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("transcript_chunks", "context")
    op.drop_index("ix_exchanges_video_start", table_name="exchanges")
    op.drop_table("exchanges")
