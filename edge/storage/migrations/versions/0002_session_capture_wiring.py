"""session submit state, pair slots and replay provenance (EDGE-M1-03 #6)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("capture_sessions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("submitted_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("image_pairs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("position", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("provenance", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("image_pairs", schema=None) as batch_op:
        batch_op.drop_column("provenance")
        batch_op.drop_column("position")
    with op.batch_alter_table("capture_sessions", schema=None) as batch_op:
        batch_op.drop_column("submitted_at")
