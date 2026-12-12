"""v1 sync payload: samples and payloads built at the first claim

Adds the sample a session and each pair belong to, and lets an outbox row wait for its
api-server ``/v1/edge/sync`` body until the worker first claims it (EDGE-M2-02 #13). Rows still
pending with the pre-v1 body can never be accepted by the server, and their pairs have no
sample, so they become ``failed``; their data stays.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRE_V1_ERROR = "pre-v1 sync payload; recapture under a sample"
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def upgrade() -> None:
    with op.batch_alter_table("capture_sessions") as batch_op:
        batch_op.add_column(sa.Column("sample_id", sa.Uuid(), nullable=True))
    with op.batch_alter_table("image_pairs") as batch_op:
        batch_op.add_column(sa.Column("sample_id", sa.Uuid(), nullable=True))
    with op.batch_alter_table("sync_outbox") as batch_op:
        batch_op.alter_column("payload", existing_type=sa.String(), nullable=True)
        batch_op.alter_column("payload_sha256", existing_type=sa.String(), nullable=True)
    op.execute(
        sa.text(
            "UPDATE sync_outbox SET status = 'failed', last_error = :e WHERE status = 'pending'"
        ).bindparams(e=PRE_V1_ERROR)
    )


def downgrade() -> None:
    # Unbuilt rows have no body for the old NOT NULL columns: keep them, failed, with an empty
    # body and its digest (sha256 of b""), rather than delete queue rows.
    op.execute(
        sa.text(
            "UPDATE sync_outbox SET payload = '', payload_sha256 = :d, status = 'failed',"
            " last_error = :e WHERE payload IS NULL"
        ).bindparams(d=EMPTY_SHA256, e="unbuilt v1 payload at downgrade")
    )
    with op.batch_alter_table("sync_outbox") as batch_op:
        batch_op.alter_column("payload_sha256", existing_type=sa.String(), nullable=False)
        batch_op.alter_column("payload", existing_type=sa.String(), nullable=False)
    with op.batch_alter_table("image_pairs") as batch_op:
        batch_op.drop_column("sample_id")
    with op.batch_alter_table("capture_sessions") as batch_op:
        batch_op.drop_column("sample_id")
