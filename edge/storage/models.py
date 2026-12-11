"""SQLAlchemy mappings for the local capture and sync ledger."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator[datetime]):
    """Store instants as UTC-naive SQLite values and return aware UTC values."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime values must include a timezone")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class CaptureSession(Base):
    __tablename__ = "capture_sessions"
    __table_args__ = (
        CheckConstraint(
            "capture_source IN ('dataset_replay', 'legacy_rpi_noir', 'pi5_conveyor_v2')",
            name="ck_capture_sessions_capture_source",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    capture_source: Mapped[str] = mapped_column(String(32), nullable=False)
    device_id: Mapped[str | None] = mapped_column(String(36))
    sample_id: Mapped[str | None] = mapped_column(String(36))
    cultivar_id: Mapped[str | None] = mapped_column(String(36))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    metadata_json: Mapped[str | None] = mapped_column(Text)
    image_pairs: Mapped[list[ImagePair]] = relationship(back_populates="capture_session")


class ImagePair(Base):
    __tablename__ = "image_pairs"
    __table_args__ = (
        CheckConstraint("length(rgb_sha256) = 64", name="ck_image_pairs_rgb_sha256_length"),
        CheckConstraint("length(nir_sha256) = 64", name="ck_image_pairs_nir_sha256_length"),
        CheckConstraint("exposure >= 0", name="ck_image_pairs_exposure_nonnegative"),
        CheckConstraint("gain >= 0", name="ck_image_pairs_gain_nonnegative"),
        Index("ix_image_pairs_session_id", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("capture_sessions.id", ondelete="RESTRICT"), nullable=False
    )
    rgb_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    nir_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    exposure: Mapped[int] = mapped_column(Integer, nullable=False)
    gain: Mapped[int] = mapped_column(Integer, nullable=False)
    illumination_state: Mapped[str] = mapped_column(String(32), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    qc_status: Mapped[str] = mapped_column(String(32), nullable=False)
    qc_flags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    metadata_json: Mapped[str | None] = mapped_column(Text)
    capture_session: Mapped[CaptureSession] = relationship(back_populates="image_pairs")
    outbox: Mapped[SyncOutbox | None] = relationship(back_populates="image_pair", uselist=False)


class SyncOutbox(Base):
    __tablename__ = "sync_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'acknowledged', 'quarantined_conflict')",
            name="ck_sync_outbox_status",
        ),
        CheckConstraint("retry_count >= 0", name="ck_sync_outbox_retry_count_nonnegative"),
        CheckConstraint(
            "length(payload_sha256) = 64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'",
            name="ck_sync_outbox_payload_sha256",
        ),
        UniqueConstraint("idempotency_key", name="uq_sync_outbox_idempotency_key"),
        Index("ix_sync_outbox_status_next_attempt", "status", "next_attempt_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    image_pair_id: Mapped[str] = mapped_column(
        ForeignKey("image_pairs.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    run_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, server_default=func.current_timestamp()
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, server_default=func.current_timestamp()
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    image_pair: Mapped[ImagePair] = relationship(back_populates="outbox")
