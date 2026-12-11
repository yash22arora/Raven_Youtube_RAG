"""initial schema: channels, videos, transcripts, transcript_chunks, chunk_claims, query_logs

Revision ID: 0001
Revises:
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIM = 1536  # text-embedding-3-small; frozen here on purpose (see raven.config)


def _ts() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "channels",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("youtube_channel_id", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("uploads_playlist_id", sa.String(64)),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts(),
    )

    op.create_table(
        "videos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("youtube_video_id", sa.String(32), nullable=False, unique=True),
        sa.Column(
            "channel_id",
            sa.Integer,
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer),
        sa.Column("transcript_status", sa.String(16), nullable=False, server_default="pending"),
        _ts(),
        sa.CheckConstraint(
            "transcript_status IN ('pending', 'fetched', 'unavailable', 'failed')",
            name="ck_videos_transcript_status",
        ),
    )
    op.create_index("ix_videos_channel_published", "videos", ["channel_id", "published_at"])

    op.create_table(
        "transcripts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "video_id", sa.Integer, sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("is_generated", sa.Boolean, nullable=False),
        sa.Column("source", sa.String(32), nullable=False, server_default="youtube_captions"),
        sa.Column("segments", JSONB, nullable=False),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("video_id", "language", name="uq_transcripts_video_lang"),
    )

    op.create_table(
        "transcript_chunks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "video_id", sa.Integer, sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("chunker", sa.String(64), nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("start_seconds", sa.Float, nullable=False),
        sa.Column("end_seconds", sa.Float, nullable=False),
        sa.Column("token_count", sa.Integer),
        sa.Column("embedding", Vector(EMBEDDING_DIM)),
        sa.Column(
            "text_search",
            TSVECTOR,
            sa.Computed("to_tsvector('simple', text)", persisted=True),
        ),
        _ts(),
        sa.UniqueConstraint(
            "video_id", "chunker", "chunk_index", name="uq_chunks_video_chunker_idx"
        ),
        sa.CheckConstraint("end_seconds >= start_seconds", name="ck_chunks_time_order"),
        sa.CheckConstraint("start_seconds >= 0", name="ck_chunks_start_nonneg"),
    )
    op.create_index(
        "ix_chunks_text_search", "transcript_chunks", ["text_search"], postgresql_using="gin"
    )
    op.create_index(
        "ix_chunks_embedding_hnsw",
        "transcript_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "chunk_claims",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "chunk_id",
            sa.Integer,
            sa.ForeignKey("transcript_chunks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity", sa.Text, nullable=False),
        sa.Column("ticker", sa.String(16)),
        sa.Column("stance", sa.String(16), nullable=False),
        sa.Column("topic", sa.Text),
        sa.Column("claim", sa.Text, nullable=False),
        sa.Column("evidence_type", sa.String(32)),
        _ts(),
        sa.CheckConstraint(
            "stance IN ('bullish', 'bearish', 'neutral', 'conditional', 'uncertain')",
            name="ck_claims_stance",
        ),
    )
    op.create_index("ix_claims_entity_stance", "chunk_claims", ["entity", "stance"])

    op.create_table(
        "query_logs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("parsed_query", JSONB),
        sa.Column("retrieved", JSONB),
        sa.Column("answer", sa.Text),
        sa.Column("latency_ms", sa.Integer),
        _ts(),
    )


def downgrade() -> None:
    op.drop_table("query_logs")
    op.drop_table("chunk_claims")
    op.drop_table("transcript_chunks")
    op.drop_table("transcripts")
    op.drop_table("videos")
    op.drop_table("channels")
    # The vector extension is left installed: dropping it needs superuser and gains nothing.
