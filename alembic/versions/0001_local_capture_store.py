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
        sa.Column("device_id", sa.String(length=36), nullable=True),
        sa.Column("sample_id", sa.String(length=36), nullable=True),
        sa.Column("cultivar_id", sa.String(length=36), nullable=True),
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
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("rgb_sha256", sa.String(length=64), nullable=False),
        sa.Column("nir_sha256", sa.String(length=64), nullable=False),
        sa.Column("exposure", sa.Integer(), nullable=False),
        sa.Column("gain", sa.Integer(), nullable=False),
        sa.Column("illumination_state", sa.String(length=32), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("qc_status", sa.String(length=32), nullable=False),
        sa.Column("qc_flags_json", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.CheckConstraint("length(rgb_sha256) = 64", name="ck_image_pairs_rgb_sha256_length"),
        sa.CheckConstraint("length(nir_sha256) = 64", name="ck_image_pairs_nir_sha256_length"),
        sa.CheckConstraint("exposure >= 0", name="ck_image_pairs_exposure_nonnegative"),
        sa.CheckConstraint("gain >= 0", name="ck_image_pairs_gain_nonnegative"),
        sa.ForeignKeyConstraint(["session_id"], ["capture_sessions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_image_pairs_session_id", "image_pairs", ["session_id"])
    op.create_table(
        "sync_outbox",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("idempotency_key", sa.String(length=36), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("image_pair_id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'acknowledged', 'quarantined_conflict')",
            name="ck_sync_outbox_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_sync_outbox_retry_count_nonnegative"),
        sa.CheckConstraint(
            "length(payload_sha256) = 64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'",
            name="ck_sync_outbox_payload_sha256",
        ),
        sa.ForeignKeyConstraint(["image_pair_id"], ["image_pairs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("image_pair_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_sync_outbox_idempotency_key"),
    )
    op.create_index(
        "ix_sync_outbox_status_next_attempt", "sync_outbox", ["status", "next_attempt_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_sync_outbox_status_next_attempt", table_name="sync_outbox")
    op.drop_table("sync_outbox")
    op.drop_index("ix_image_pairs_session_id", table_name="image_pairs")
    op.drop_table("image_pairs")
    op.drop_table("capture_sessions")
