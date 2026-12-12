"""outbox worker state

Adds the ``failed`` status, attempt bookkeeping and the server's 409/422 body for the sync
worker (EDGE-M1-05 #8), plus an index for its pick query.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "status IN ('pending', 'acknowledged', 'quarantined_conflict')"
NEW_STATUSES = "status IN ('pending', 'acknowledged', 'quarantined_conflict', 'failed')"


def upgrade() -> None:
    # recreate="always": SQLite cannot alter a CHECK constraint in place.
    with op.batch_alter_table("sync_outbox", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("last_attempt_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("last_error", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("server_response", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("acknowledged_at", sa.DateTime(), nullable=True))
        batch_op.drop_constraint(op.f("ck_sync_outbox_status"), type_="check")
        batch_op.create_check_constraint(op.f("ck_sync_outbox_status"), NEW_STATUSES)
        batch_op.create_index("ix_sync_outbox_due", ["status", "next_attempt_at"], unique=False)


def downgrade() -> None:
    op.execute("UPDATE sync_outbox SET status = 'pending' WHERE status = 'failed'")
    with op.batch_alter_table("sync_outbox", recreate="always") as batch_op:
        batch_op.drop_index("ix_sync_outbox_due")
        batch_op.drop_constraint(op.f("ck_sync_outbox_status"), type_="check")
        batch_op.create_check_constraint(op.f("ck_sync_outbox_status"), OLD_STATUSES)
        batch_op.drop_column("acknowledged_at")
        batch_op.drop_column("server_response")
        batch_op.drop_column("last_error")
        batch_op.drop_column("last_attempt_at")
