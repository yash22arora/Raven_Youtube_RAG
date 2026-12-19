"""chapters: videos.chapters (parsed from the description) and transcript_chunks.topics

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # NULL = not parsed yet; [] = parsed, the description has no valid chapter list.
    op.add_column("videos", sa.Column("chapters", postgresql.JSONB(), nullable=True))
    op.add_column(
        "transcript_chunks",
        sa.Column(
            "topics",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    # GIN makes "topics @> ARRAY['NVIDIA']" (a topic filter at retrieval time) an index lookup.
    op.create_index(
        "ix_transcript_chunks_topics", "transcript_chunks", ["topics"], postgresql_using="gin"
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_chunks_topics", table_name="transcript_chunks")
    op.drop_column("transcript_chunks", "topics")
    op.drop_column("videos", "chapters")
