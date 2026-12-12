"""Crash injection: kill the writer at each stage, restart, and check the invariants."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from edge.storage import open_storage
from edge.storage.check import check
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.storage.repository import record_pair
from tests.crash_child import KILLED, NIR, RGB, STAGES

CHILD = Path(__file__).with_name("crash_child.py")
ROOT = CHILD.parents[1]


@pytest.mark.parametrize("stage", STAGES)
def test_restart_after_kill_keeps_rows_and_blobs_consistent(tmp_path, stage):
    child = subprocess.run(
        [sys.executable, str(CHILD), str(tmp_path), stage], cwd=ROOT, capture_output=True
    )
    assert child.returncode == KILLED, child.stderr.decode()

    engine, blobs = open_storage(tmp_path)  # the service's startup path
    try:
        with Session(engine) as db:
            assert check(db, blobs)[0] == []
            assert list(blobs.tmp.iterdir()) == []
            committed = 1 if stage == "after_commit" else 0
            pairs = db.scalar(select(func.count()).select_from(ImagePair))
            outbox = db.scalar(select(func.count()).select_from(SyncOutbox))
            assert (pairs, outbox) == (committed, committed)

            # The operator retakes the same capture after the restart.
            record_pair(
                db,
                blobs,
                session_id=db.scalars(select(CaptureSession.id)).one(),
                rgb=RGB,
                nir=NIR,
                capture_source="dataset_replay",
                is_synthetic=True,
                held=True,
                captured_at=datetime.now(UTC),
            )
            assert check(db, blobs) == ([], [])
    finally:
        engine.dispose()
