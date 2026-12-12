"""Capture session lifecycle on local storage (EDGE-M1-03 #6).

Callers hold the backend's capture lock around every change here, so a session never changes
under a capture that is being stored.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session as Db

from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.storage.repository import delete_pair_rows

# Training pairs have no operator session; they share this hidden one.
TRAINING_SESSION_ID = UUID("7a1d0000-0000-4000-8000-000000000001")


class SessionNotFound(LookupError):
    pass


class SessionClosed(Exception):
    """The session is submitted (read-only) or cannot be submitted."""


class SampleMissing(Exception):
    """No api-server sample to capture under: the session has none, or no training sample is set.

    Refused before the camera fires: every pair must name the sample the server files it under.
    """


def get_open(db: Db, session_id: UUID) -> CaptureSession:
    session = None if session_id == TRAINING_SESSION_ID else db.get(CaptureSession, session_id)
    if session is None:
        raise SessionNotFound
    if session.submitted_at is not None:
        raise SessionClosed
    return session


def pairs(db: Db, session_id: UUID) -> list[ImagePair]:
    """The session's pairs in slot order; a pair's index is its place in this list plus one."""
    query = select(ImagePair).where(ImagePair.session_id == session_id)
    return list(db.scalars(query.order_by(ImagePair.position, ImagePair.created_at)))


def delete_pair(db: Db, session_id: UUID, pair_id: UUID) -> CaptureSession:
    session = get_open(db, session_id)
    pair = db.get(ImagePair, pair_id)
    if pair is not None and pair.session_id == session_id:
        delete_pair_rows(db, pair_id)
        db.commit()
    return session


def discard(db: Db, session_id: UUID) -> None:
    """Delete an unsubmitted session and its held pairs; blobs stay. A submitted one is kept."""
    try:
        get_open(db, session_id)
    except (SessionNotFound, SessionClosed):
        return
    for pair_id in list(db.scalars(select(ImagePair.id).where(ImagePair.session_id == session_id))):
        delete_pair_rows(db, pair_id)
    db.execute(delete(CaptureSession).where(CaptureSession.id == session_id))
    db.commit()


def submit(db: Db, session_id: UUID) -> int:
    """Close the session and release its held outbox rows for sync. Returns the pair count."""
    session = get_open(db, session_id)
    pair_ids = list(db.scalars(select(ImagePair.id).where(ImagePair.session_id == session_id)))
    if not pair_ids:
        raise SessionClosed
    now = datetime.now(UTC)
    session.submitted_at = now
    db.execute(
        update(SyncOutbox)
        .where(SyncOutbox.image_pair_id.in_(pair_ids), SyncOutbox.next_attempt_at.is_(None))
        .values(next_attempt_at=now)
    )
    db.commit()
    return len(pair_ids)


def training_session(db: Db) -> CaptureSession:
    session = db.get(CaptureSession, TRAINING_SESSION_ID)
    if session is None:
        session = CaptureSession(id=TRAINING_SESSION_ID, name="Training", storage_label="training")
        db.add(session)
        db.commit()
    return session
