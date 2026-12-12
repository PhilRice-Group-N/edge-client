"""Capture service: grab a pair and store it under one capture lock (EDGE-M1-03 #6)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from edge import sessions
from edge.hal import CaptureBackend
from edge.storage.blobs import BlobStore
from edge.storage.models import ImagePair
from edge.storage.repository import record_pair


def capture_pair(
    db: Db,
    blobs: BlobStore,
    backend: CaptureBackend,
    session_id: UUID,
    *,
    replace_pair_id: UUID | None = None,
    training: bool = False,
) -> tuple[ImagePair, int]:
    """Store a new pair in the session, or retake ``replace_pair_id`` in its slot.

    Raises ``CaptureBusy`` while another capture runs, and the ``edge.sessions`` errors for an
    unknown or submitted session. Training pairs are queued for sync at once; session pairs are
    held until the session is submitted. Returns the pair and its 1-based index, both read under
    the lock, so a discard waiting on the lock cannot delete the pair before the caller sees it.
    """
    with backend.locked():
        # Checked before the camera fires: a rejected request must not consume a capture.
        if training:
            sessions.training_session(db)
            replace_pair_id = None  # training pairs are queued at once and never retaken
        else:
            sessions.get_open(db, session_id)
        bundle = backend.grab()
        query = select(ImagePair.id, ImagePair.position).where(ImagePair.session_id == session_id)
        slots = dict(db.execute(query).all())
        if replace_pair_id in slots:
            replaces, position = replace_pair_id, slots[replace_pair_id]
        else:
            replaces, position = None, max((p or 0 for p in slots.values()), default=0) + 1
        pair = record_pair(
            db,
            blobs,
            session_id=session_id,
            rgb=bundle.rgb,
            nir=bundle.nir,
            capture_source=bundle.capture_source,
            is_synthetic=bundle.is_synthetic,
            held=not training,
            captured_at=bundle.captured_at,
            exposure_us=bundle.exposure_us,
            analogue_gain=bundle.analogue_gain,
            illumination=bundle.illumination,
            position=position,
            provenance=bundle.provenance,
            replaces=replaces,
        )
        # Load and detach while locked: a discard waiting on the lock may delete the row next.
        db.refresh(pair)
        db.expunge(pair)
        others = [p or 0 for pid, p in slots.items() if pid != replaces]
        return pair, 1 + sum(p < (position or 0) for p in others)  # 0001 rows have no slot
