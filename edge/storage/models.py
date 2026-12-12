"""Local capture tables (EDGE-M1-02 #5), aligned with the contracts ERD Part A.

Proposed schema: it needs Shared Edge approval. DEVICES, ASSETS, JOB_QUEUE and run uploads are
left out until an edge feature uses them.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

CAPTURE_SOURCES = ("dataset_replay", "legacy_rpi_noir", "pi5_conveyor_v2")
OUTBOX_STATUSES = ("pending", "acknowledged", "quarantined_conflict")


def _now() -> datetime:
    return datetime.now(UTC)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    # Named constraints let later SQLite batch migrations find and replace them.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {datetime: DateTime(timezone=True)}


class CaptureSession(Base):
    __tablename__ = "capture_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]
    operator_name: Mapped[str | None]
    variety: Mapped[str | None]
    storage_label: Mapped[str]
    device_id: Mapped[UUID | None]  # no FK: DEVICES arrives with EDGE-M2-01 #12
    created_at: Mapped[datetime] = mapped_column(default=_now)


class ImagePair(Base):
    __tablename__ = "image_pairs"
    __table_args__ = (
        CheckConstraint(_one_of("capture_source", CAPTURE_SOURCES), name="capture_source"),
        CheckConstraint("length(rgb_sha256) = 64", name="rgb_sha256"),
        CheckConstraint("length(nir_sha256) = 64", name="nir_sha256"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(ForeignKey("capture_sessions.id"), index=True)
    capture_source: Mapped[str]
    is_synthetic: Mapped[bool]  # no default: every writer must state it
    rgb_sha256: Mapped[str]
    nir_sha256: Mapped[str]
    exposure_us: Mapped[int | None]
    analogue_gain: Mapped[float | None]
    illumination: Mapped[str | None]
    qc_status: Mapped[str] = mapped_column(default="not_run")
    qc_flags: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    captured_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class SyncOutbox(Base):
    __tablename__ = "sync_outbox"
    __table_args__ = (CheckConstraint(_one_of("status", OUTBOX_STATUSES), name="status"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    payload: Mapped[str]  # the exact body every retry sends, so payload_sha256 never drifts
    payload_sha256: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    retry_count: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None]  # NULL = held until the operator submits
    image_pair_id: Mapped[UUID] = mapped_column(ForeignKey("image_pairs.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
