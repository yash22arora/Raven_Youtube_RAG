"""embedding_cache: every text ever embedded, keyed by (model, sha256 of the text)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIM = 1536  # same frozen size as transcript_chunks.embedding


def upgrade() -> None:
    op.create_table(
        "embedding_cache",
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("model", "text_hash", name="pk_embedding_cache"),
    )
    # No vector index: this table is only ever looked up by exact key, never searched by similarity.


def downgrade() -> None:
    op.drop_table("embedding_cache")
