"""Local capture tables (EDGE-M1-02 #5), aligned with the contracts ERD Part A.

Proposed schema: it needs Shared Edge approval. DEVICES, ASSETS, JOB_QUEUE and run uploads are
left out until an edge feature uses them.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    TypeDecorator,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

CAPTURE_SOURCES = ("dataset_replay", "legacy_rpi_noir", "pi5_conveyor_v2")
# failed: the server rejected the request as invalid (400/422); retries stop until an operator acts.
OUTBOX_STATUSES = ("pending", "acknowledged", "quarantined_conflict", "failed")


def _now() -> datetime:
    return datetime.now(UTC)


def _hex64(column: str) -> str:
    return f"length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class UTCDateTime(TypeDecorator):
    """SQLite drops tzinfo, so store UTC wall time and attach UTC on read. Naive input is a bug."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware")
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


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
    type_annotation_map = {datetime: UTCDateTime}


class CaptureSession(Base):
    __tablename__ = "capture_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]
    operator_name: Mapped[str | None]
    variety: Mapped[str | None]
    storage_label: Mapped[str]
    device_id: Mapped[UUID | None]  # no FK: DEVICES arrives with EDGE-M2-01 #12
    sample_id: Mapped[UUID | None]  # api-server sample (pre-registered); captures need one
    submitted_at: Mapped[datetime | None]  # set once; a submitted session is read-only
    created_at: Mapped[datetime] = mapped_column(default=_now)


class ImagePair(Base):
    __tablename__ = "image_pairs"
    __table_args__ = (
        CheckConstraint(_one_of("capture_source", CAPTURE_SOURCES), name="capture_source"),
        CheckConstraint(_hex64("rgb_sha256"), name="rgb_sha256"),
        CheckConstraint(_hex64("nir_sha256"), name="nir_sha256"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(ForeignKey("capture_sessions.id"), index=True)
    capture_source: Mapped[str]
    sample_id: Mapped[UUID | None]  # pinned at capture: the session's, or the training sample
    is_synthetic: Mapped[bool]  # no default: every writer must state it
    rgb_sha256: Mapped[str]
    nir_sha256: Mapped[str]
    exposure_us: Mapped[int | None]
    analogue_gain: Mapped[float | None]
    illumination: Mapped[str | None]
    qc_status: Mapped[str] = mapped_column(default="not_run")
    qc_flags: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    captured_at: Mapped[datetime]
    position: Mapped[int | None]  # slot within the session; a retake reuses the slot
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # replay: original + replay
    created_at: Mapped[datetime] = mapped_column(default=_now)


class SyncOutbox(Base):
    __tablename__ = "sync_outbox"
    __table_args__ = (
        CheckConstraint(_one_of("status", OUTBOX_STATUSES), name="status"),
        CheckConstraint(_hex64("payload_sha256"), name="payload_sha256"),
        Index("ix_sync_outbox_due", "status", "next_attempt_at"),  # the worker's pick query
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    # The exact body every retry sends, so payload_sha256 never drifts. NULL until the first
    # claim builds it: the device id it carries may not be enrolled yet at capture.
    payload: Mapped[str | None]
    payload_sha256: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="pending")
    retry_count: Mapped[int] = mapped_column(default=0)  # attempts started, committed before I/O
    next_attempt_at: Mapped[datetime | None]  # NULL = held until the operator submits
    image_pair_id: Mapped[UUID] = mapped_column(ForeignKey("image_pairs.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    last_attempt_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    server_response: Mapped[str | None]  # body of a 409 or 422, kept for operator review
    acknowledged_at: Mapped[datetime | None]
