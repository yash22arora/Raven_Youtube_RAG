"""voice suggestions for the speaker check (a guess to confirm, never applied)

Revision ID: 0012
Revises: 0011
Create Date: 2027-01-01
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
    op.add_column("video_speakers", sa.Column("suggested_name", sa.String(200), nullable=True))
    op.add_column("video_speakers", sa.Column("suggestion_reason", sa.Text(), nullable=True))
    # people the title / description / chapters name; null = not worked out yet
    op.add_column("videos", sa.Column("people_mentioned", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("videos", "people_mentioned")
    op.drop_column("video_speakers", "suggestion_reason")
    op.drop_column("video_speakers", "suggested_name")
