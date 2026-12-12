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
) -> ImagePair:
    """Store a new pair in the session, or retake ``replace_pair_id`` in its slot.

    Raises ``CaptureBusy`` while another capture runs, and the ``edge.sessions`` errors for an
    unknown or submitted session. Training pairs are queued for sync at once; session pairs are
    held until the session is submitted.
    """
    with backend.capture() as bundle:
        # Checked under the lock, so a submit or discard cannot slip in before the pair is stored.
        if training:
            sessions.training_session(db)
        else:
            sessions.get_open(db, session_id)
        query = select(ImagePair.id, ImagePair.position).where(ImagePair.session_id == session_id)
        slots = dict(db.execute(query).all())
        if replace_pair_id in slots:
            replaces, position = replace_pair_id, slots[replace_pair_id]
        else:
            replaces, position = None, max((p or 0 for p in slots.values()), default=0) + 1
        return record_pair(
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
