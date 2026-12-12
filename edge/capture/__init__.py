"""Capture service: grab, QC and store a pair under one capture lock (EDGE-M1-03 #6, #7)."""

import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from edge import sessions
from edge.hal import CaptureBackend
from edge.qc import CaptureQc, CaptureQcFailed
from edge.storage.blobs import BlobStore
from edge.storage.models import ImagePair
from edge.storage.repository import record_pair

logger = logging.getLogger(__name__)


def capture_pair(
    db: Db,
    blobs: BlobStore,
    backend: CaptureBackend,
    qc: CaptureQc,
    session_id: UUID,
    *,
    replace_pair_id: UUID | None = None,
    training: bool = False,
    training_sample_id: UUID | None = None,
) -> tuple[ImagePair, int]:
    """Store a new pair in the session, or retake ``replace_pair_id`` in its slot.

    Raises ``CaptureBusy`` while another capture runs, and the ``edge.sessions`` errors for an
    unknown or submitted session. The pair is filed under the session's sample, or
    ``training_sample_id``; without one it is still stored (offline capture keeps working while
    OD-16 is open) and its outbox row fails at sync, data kept. Every pair goes through
    Capture QC first: a failed pair raises ``CaptureQcFailed`` and is not stored; a passed or
    flagged one is stored with its QC report.
    Training pairs are queued for sync at once; session pairs are held until the session is
    submitted. Returns the pair and its 1-based index, both read under the lock, so a discard
    waiting on the lock cannot delete the pair before the caller sees it.
    """
    with backend.locked():
        # Checked before the camera fires: a rejected request must not consume a capture.
        if training:
            sessions.training_session(db)
            sample_id = training_sample_id
            replace_pair_id = None  # training pairs are queued at once and never retaken
        else:
            sample_id = sessions.get_open(db, session_id).sample_id
        bundle = backend.grab()
        result = qc.evaluate(bundle.rgb, bundle.nir, capture_source=bundle.capture_source)
        # The QC log line is the evidence EDGE-OBJ-02 asks for, failed pairs included.
        logger.info("Capture QC %s: %s", result.status, result.report)
        if result.status == "failed":
            raise CaptureQcFailed(result)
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
            sample_id=sample_id,
            rgb=bundle.rgb,
            nir=bundle.nir,
            capture_source=bundle.capture_source,
            is_synthetic=bundle.is_synthetic,
            held=not training,
            captured_at=bundle.captured_at,
            exposure_us=bundle.exposure_us,
            analogue_gain=bundle.analogue_gain,
            illumination=bundle.illumination,
            qc_status=result.status,
            qc_flags=result.report,
            position=position,
            provenance=bundle.provenance,
            replaces=replaces,
        )
        # Load and detach while locked: a discard waiting on the lock may delete the row next.
        db.refresh(pair)
        db.expunge(pair)
        others = [p or 0 for pid, p in slots.items() if pid != replaces]
        return pair, 1 + sum(p < (position or 0) for p in others)  # 0001 rows have no slot
