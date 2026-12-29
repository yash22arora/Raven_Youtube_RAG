"""llm_cache (paid LLM answers, keyed by model + prompt hash); exchanges.source / confidence

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_cache",
        sa.Column("model", sa.String(64), primary_key=True),
        sa.Column("prompt_hash", sa.String(64), primary_key=True),  # sha256 of system + user
        sa.Column("answer", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    # How the exchange's question was decided: host (2e rules), rules (2f text rules), llm.
    op.add_column(
        "exchanges", sa.Column("source", sa.String(16), server_default="host", nullable=False)
    )
    op.add_column("exchanges", sa.Column("confidence", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("exchanges", "confidence")
    op.drop_column("exchanges", "source")
    op.drop_table("llm_cache")
