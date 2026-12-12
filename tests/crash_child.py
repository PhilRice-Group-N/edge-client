"""Child process for test_crash.py: record one pair and die at the named write stage.

``os._exit`` skips every cleanup handler, like a process kill. It does not simulate power loss.
"""

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from edge.storage import open_storage
from edge.storage.repository import create_session, record_pair

KILLED = 86
RGB, NIR = b"synthetic rgb", b"synthetic nir"

# stage -> (object, attribute, which call dies, die after the real call instead of before)
STAGES = {
    "before_file_fsync": (os, "fsync", 1, False),
    "before_rename": (os, "replace", 1, False),
    "after_rename_before_dir_fsync": (os, "replace", 1, True),
    "before_second_blob_rename": (os, "replace", 2, False),
    "before_commit": (Session, "commit", 1, False),
    "after_commit": (Session, "commit", 1, True),
}


def die_at(stage: str) -> None:
    owner, name, nth, after = STAGES[stage]
    real = getattr(owner, name)
    calls = 0

    def wrapper(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == nth and not after:
            os._exit(KILLED)
        result = real(*args, **kwargs)
        if calls == nth:
            os._exit(KILLED)
        return result

    setattr(owner, name, wrapper)


def main(data_dir: str, stage: str) -> None:
    engine, blobs = open_storage(Path(data_dir))
    with Session(engine) as db:
        session = create_session(db, name="Crash", storage_label="crash")
        die_at(stage)
        record_pair(
            db,
            blobs,
            session_id=session.id,
            rgb=RGB,
            nir=NIR,
            capture_source="dataset_replay",
            is_synthetic=True,
            held=True,
            captured_at=datetime.now(UTC),
        )
    sys.exit("the write finished without reaching the crash stage")


if __name__ == "__main__":
    main(*sys.argv[1:])
