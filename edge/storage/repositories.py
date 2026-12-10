"""Atomic pair plus outbox persistence operations."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from edge.storage.blob_store import BlobStore
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox


class CaptureRepository:
    def __init__(self, session: Session, blob_store: BlobStore) -> None:
        self.session = session
        self.blob_store = blob_store

    def create_session(
        self,
        capture_source: str,
        *,
        started_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> CaptureSession:
        capture = CaptureSession(
            id=session_id or str(uuid4()),
            capture_source=capture_source,
            started_at=started_at or datetime.now(UTC),
            metadata_json=json.dumps(metadata, sort_keys=True) if metadata is not None else None,
        )
        self.session.add(capture)
        return capture

    def persist_pair(
        self,
        capture_session_id: str,
        rgb: bytes,
        nir: bytes,
        *,
        captured_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        pair_id: str | None = None,
        before_commit: Callable[[], None] | None = None,
    ) -> ImagePair:
        # Durable blobs precede the DB transaction's commit point.
        rgb_digest = self.blob_store.put(rgb)
        nir_digest = self.blob_store.put(nir)
        pair = ImagePair(
            id=pair_id or str(uuid4()),
            capture_session_id=capture_session_id,
            rgb_sha256=rgb_digest,
            nir_sha256=nir_digest,
            captured_at=captured_at or datetime.now(UTC),
            metadata_json=json.dumps(metadata, sort_keys=True) if metadata is not None else None,
        )
        try:
            with self.session.begin():
                self.session.add(pair)
                self.session.add(SyncOutbox(image_pair=pair, status="pending"))
                self.session.flush()
                if before_commit is not None:
                    before_commit()
        except Exception:
            self.session.rollback()
            raise
        return pair


class OutboxRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def pending(self, limit: int = 100) -> list[SyncOutbox]:
        return list(
            self.session.query(SyncOutbox)
            .filter(SyncOutbox.status == "pending")
            .order_by(SyncOutbox.created_at, SyncOutbox.id)
            .limit(limit)
            .all()
        )
