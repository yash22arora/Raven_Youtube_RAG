"""ingest_jobs (add a video from the UI; the home worker runs them) and worker_status

Revision ID: 0011
Revises: 0010
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.func.now()


def upgrade() -> None:
    op.create_table(
        "ingest_jobs",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("youtube_video_id", sa.String(11), nullable=False),
        sa.Column("client_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("stage", sa.String(16), nullable=True),
        sa.Column("stage_progress", sa.Float(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stages", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "video_id", sa.Integer(), sa.ForeignKey("videos.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("worker", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('queued', 'running', 'done', 'failed', 'rejected')",
            name="ck_ingest_jobs_status",
        ),
        sa.CheckConstraint(
            "youtube_video_id ~ '^[A-Za-z0-9_-]{11}$'", name="ck_ingest_jobs_video_id"
        ),
    )
    op.create_index("ix_ingest_jobs_status_created", "ingest_jobs", ["status", "created_at"])
    op.create_index("ix_ingest_jobs_client_created", "ingest_jobs", ["client_hash", "created_at"])
    op.create_index(  # at most one live job per video
        "ux_ingest_jobs_active_video",
        "ingest_jobs",
        ["youtube_video_id"],
        unique=True,
        postgresql_where=sa.text("status in ('queued', 'running')"),
    )
    op.create_table(
        "worker_status",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("version", sa.String(32), nullable=True),
        sa.Column("current_job", sa.String(16), nullable=True),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table("worker_status")
    op.drop_index("ux_ingest_jobs_active_video", table_name="ingest_jobs")
    op.drop_index("ix_ingest_jobs_client_created", table_name="ingest_jobs")
    op.drop_index("ix_ingest_jobs_status_created", table_name="ingest_jobs")
    op.drop_table("ingest_jobs")
