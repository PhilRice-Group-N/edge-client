"""Child process for test_sync_crash.py: run one outbox step and die at the named stage.

``os._exit`` skips every cleanup handler, like a process kill. It does not simulate power loss.
"""

import os
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from edge.storage import open_storage
from edge.sync.client import SyncClient
from edge.sync.fake_server import DEFAULT_DEVICE_ID, DEFAULT_TOKEN
from edge.sync.worker import OutboxWorker

KILLED = 86
DEVICE_ID = DEFAULT_DEVICE_ID  # run as a script, so tests.sync_support is not importable

# stage -> (object, attribute, which call dies, die after the real call instead of before)
STAGES = {
    "after_attempt_commit": (Session, "commit", 1, True),  # nothing sent yet
    "after_first_asset": (SyncClient, "upload_asset", 1, True),  # one asset stored
    "before_sync_post": (SyncClient, "post_sync", 1, False),  # both assets stored
    "after_server_commit": (SyncClient, "post_sync", 1, True),  # server acked; local unaware
    "before_ack_commit": (Session, "commit", 2, False),  # ack in hand, not yet durable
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


def main(data_dir: str, url: str, stage: str) -> None:
    engine, blobs = open_storage(Path(data_dir))
    client = SyncClient(url, device_id=DEVICE_ID, device_token=DEFAULT_TOKEN, timeout=10)
    worker = OutboxWorker(engine, blobs, client)
    die_at(stage)
    worker.run_once()
    sys.exit("the step finished without reaching the crash stage")


if __name__ == "__main__":
    main(*sys.argv[1:])
