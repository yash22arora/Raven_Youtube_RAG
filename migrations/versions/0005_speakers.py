"""speakers: people, diarizations, video_speakers and transcript_chunks.speakers

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "people",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        # Voice profile: no fixed size, it depends on the diarization model.
        sa.Column("voice_embedding", Vector(), nullable=True),
        sa.Column("voice_samples", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "diarizations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "video_id",
            sa.Integer(),
            sa.ForeignKey("videos.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("model", sa.String(128), nullable=False),
        # [{"start": 0.0, "end": 12.4, "label": "SPEAKER_00"}, ...]
        sa.Column("turns", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "video_speakers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "video_id",
            sa.Integer(),
            sa.ForeignKey("videos.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(32), nullable=False),  # SPEAKER_00 ...
        sa.Column(
            "person_id",
            sa.Integer(),
            sa.ForeignKey("people.id", ondelete="SET NULL"),
            nullable=True,
        ),
        # verified / probable / unknown; an 'unknown' voice is never shown with a name.
        sa.Column("attribution", sa.String(16), server_default="unknown", nullable=False),
        sa.Column("method", sa.String(16), nullable=True),  # manual / llm / voice
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("embedding", Vector(), nullable=True),
        sa.Column("speaking_seconds", sa.Float(), server_default="0", nullable=False),
        sa.UniqueConstraint("video_id", "label", name="uq_video_speakers_video_label"),
    )
    op.add_column(
        "transcript_chunks",
        sa.Column(
            "speakers",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    # GIN makes "speakers @> ARRAY['Nikhil Kamath']" (a speaker filter) an index lookup.
    op.create_index(
        "ix_transcript_chunks_speakers", "transcript_chunks", ["speakers"], postgresql_using="gin"
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_chunks_speakers", table_name="transcript_chunks")
    op.drop_column("transcript_chunks", "speakers")
    op.drop_table("video_speakers")
    op.drop_table("diarizations")
    op.drop_table("people")
