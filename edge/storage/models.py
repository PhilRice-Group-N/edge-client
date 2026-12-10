"""SQLAlchemy mappings for the local capture and sync ledger."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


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
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[str | None] = mapped_column(Text)
    image_pairs: Mapped[list[ImagePair]] = relationship(back_populates="capture_session")


class ImagePair(Base):
    __tablename__ = "image_pairs"
    __table_args__ = (
        CheckConstraint("length(rgb_sha256) = 64", name="ck_image_pairs_rgb_sha256_length"),
        CheckConstraint("length(nir_sha256) = 64", name="ck_image_pairs_nir_sha256_length"),
        Index("ix_image_pairs_capture_session_id", "capture_session_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    capture_session_id: Mapped[str] = mapped_column(
        ForeignKey("capture_sessions.id", ondelete="RESTRICT"), nullable=False
    )
    rgb_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    nir_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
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
        Index("ix_sync_outbox_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    image_pair_id: Mapped[str] = mapped_column(
        ForeignKey("image_pairs.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    image_pair: Mapped[ImagePair] = relationship(back_populates="outbox")
