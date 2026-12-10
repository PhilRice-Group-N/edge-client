"""Create capture, pair, and sync outbox tables."""

import sqlalchemy as sa

from alembic import op

revision = "0001_local_capture_store"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capture_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("capture_source", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "capture_source IN ('dataset_replay', 'legacy_rpi_noir', 'pi5_conveyor_v2')",
            name="ck_capture_sessions_capture_source",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "image_pairs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("capture_session_id", sa.String(length=36), nullable=False),
        sa.Column("rgb_sha256", sa.String(length=64), nullable=False),
        sa.Column("nir_sha256", sa.String(length=64), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.CheckConstraint("length(rgb_sha256) = 64", name="ck_image_pairs_rgb_sha256_length"),
        sa.CheckConstraint("length(nir_sha256) = 64", name="ck_image_pairs_nir_sha256_length"),
        sa.ForeignKeyConstraint(
            ["capture_session_id"], ["capture_sessions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_image_pairs_capture_session_id", "image_pairs", ["capture_session_id"])
    op.create_table(
        "sync_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("image_pair_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'acknowledged', 'quarantined_conflict')",
            name="ck_sync_outbox_status",
        ),
        sa.ForeignKeyConstraint(["image_pair_id"], ["image_pairs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("image_pair_id"),
    )
    op.create_index("ix_sync_outbox_status_created_at", "sync_outbox", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_sync_outbox_status_created_at", table_name="sync_outbox")
    op.drop_table("sync_outbox")
    op.drop_index("ix_image_pairs_capture_session_id", table_name="image_pairs")
    op.drop_table("image_pairs")
    op.drop_table("capture_sessions")
