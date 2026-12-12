"""Writes for capture sessions and image pairs."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from edge.storage.blobs import BlobStore
from edge.storage.models import CAPTURE_SOURCES, CaptureSession, ImagePair, SyncOutbox


def create_session(
    db: Session,
    *,
    name: str,
    storage_label: str,
    operator_name: str | None = None,
    variety: str | None = None,
    device_id: UUID | None = None,
) -> CaptureSession:
    session = CaptureSession(
        name=name,
        storage_label=storage_label,
        operator_name=operator_name,
        variety=variety,
        device_id=device_id,
    )
    db.add(session)
    db.commit()
    return session


def record_pair(
    db: Session,
    blobs: BlobStore,
    *,
    session_id: UUID,
    rgb: bytes,
    nir: bytes,
    capture_source: str,
    is_synthetic: bool,
    held: bool,
    captured_at: datetime,
    exposure_us: int | None = None,
    analogue_gain: float | None = None,
    illumination: str | None = None,
    qc_status: str = "not_run",
    qc_causes: Sequence[str] = (),
    qc_flags: dict[str, Any] | None = None,
    position: int | None = None,
    provenance: dict[str, Any] | None = None,
    replaces: UUID | None = None,
) -> ImagePair:
    """Store both originals, then commit the pair and its outbox row in one transaction.

    ``replaces`` names a pair (and its outbox row) that the same commit deletes: a retake never
    leaves both pairs, or neither.

    The blobs land first, so a crash before the commit leaves an unreferenced blob, never a row
    without its blob. A held outbox row (``next_attempt_at`` NULL) waits for the operator to
    submit the session; training pairs, which have no submit step, pass ``held=False``.
    """
    # Checked before any blob is written, so a bad call leaves nothing behind.
    if capture_source not in CAPTURE_SOURCES:
        raise ValueError(f"capture_source must be one of {CAPTURE_SOURCES}")
    if captured_at.utcoffset() is None:
        raise ValueError("captured_at must be timezone-aware")
    known = db.get(CaptureSession, session_id) is not None
    # End the read snapshot before blob I/O: a snapshot held across it makes the later write fail
    # with "database is locked" if another connection commits meanwhile, skipping busy_timeout.
    db.rollback()
    if not known:
        raise ValueError(f"unknown capture session {session_id}")

    pair = ImagePair(
        id=uuid4(),
        session_id=session_id,
        capture_source=capture_source,
        is_synthetic=is_synthetic,
        rgb_sha256=blobs.put(rgb),
        nir_sha256=blobs.put(nir),
        exposure_us=exposure_us,
        analogue_gain=analogue_gain,
        illumination=illumination,
        qc_status=qc_status,
        qc_flags=qc_flags,
        captured_at=captured_at,
        position=position,
        provenance=provenance,
    )
    key = f"capture_pair_upload:{pair.id}"
    # shortcut: the canonical body and what payload_sha256 covers are provisional; align them
    # with the api-server /v1/edge/sync contract in EDGE-M2-02 #13.
    payload = json.dumps(
        {
            "event_type": "capture_pair_upload",
            "idempotency_key": key,
            "image_pair_id": str(pair.id),
            "run_id": None,
            # The edge's QC verdict travels with the pair, so a flagged pair never syncs as passed.
            "qc": {"status": qc_status, "causes": list(qc_causes)},
            "assets": [
                {"kind": "rgb_original", "sha256": pair.rgb_sha256},
                {"kind": "nir_original", "sha256": pair.nir_sha256},
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    if replaces is not None:
        delete_pair_rows(db, replaces)
    db.add_all(
        [
            pair,
            SyncOutbox(
                idempotency_key=key,
                payload=payload,
                payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                next_attempt_at=None if held else datetime.now(UTC),
                image_pair_id=pair.id,
            ),
        ]
    )
    try:
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return pair


def delete_pair_rows(db: Session, pair_id: UUID) -> None:
    """Delete a pair and its outbox rows without committing. Its blobs stay on disk.

    Refuses a pair with an outbox row already released for sync: that data must reach the server.
    """
    released = select(SyncOutbox.id).where(
        SyncOutbox.image_pair_id == pair_id, SyncOutbox.next_attempt_at.is_not(None)
    )
    if db.scalar(released.limit(1)) is not None:
        raise ValueError(f"pair {pair_id} is already queued for sync")
    db.execute(delete(SyncOutbox).where(SyncOutbox.image_pair_id == pair_id))
    db.execute(delete(ImagePair).where(ImagePair.id == pair_id))
