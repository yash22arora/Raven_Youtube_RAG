"""how sure the speaker check's guess is (a strong one is applied as `probable`)

Revision ID: 0013
Revises: 0012
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("video_speakers", sa.Column("suggestion_confidence", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("video_speakers", "suggestion_confidence")
