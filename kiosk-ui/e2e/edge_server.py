"""E2E only: the edge service in Mode A (dataset replay) with the fake sync server, for Playwright.

Run by playwright.config.ts when E2E_MODE=http. Everything lives in a fresh temp directory:
a credential enrolled as the mock's demo device, a synthetic replay manifest and the fake
``/v1/edge`` server. Two routes exist only in this test app, never in the edge service or its
contract: ``POST /__e2e/reset`` empties local storage between tests and ``POST /__e2e/press``
presses the simulated capture button. Also test-only: new sessions are filed under a synthetic
sample, and training pairs under the same one (``training_sample_id``), so their pairs can sync.
"""

import argparse
import tempfile
import threading
import time
from pathlib import Path
from uuid import UUID

import uvicorn
from fastapi.routing import APIRoute
from sqlalchemy import delete, event
from sqlalchemy.orm import Session as Db

from edge import identity
from edge.app import create_app
from edge.hal.replay import write_synthetic_manifest
from edge.settings import Settings
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.sync.fake_server import DEFAULT_TOKEN, FakeSyncServer

# DEMO_DEVICE_ID in src/services/mock/fixtures.ts, so the specs see the same device in both modes.
DEVICE_ID = "6d6d7340-0786-4438-afae-0c85246df650"
# Synthetic; the fake server has no sample registry. The kiosk has no sample picker yet (OD-16,
# #13), so without this every kiosk session's pairs would fail at sync instead of being sent.
SAMPLE_ID = UUID("5a3b1e00-0000-4000-8000-0000000000e2")


@event.listens_for(CaptureSession, "before_insert")
def file_under_the_e2e_sample(_mapper, _connection, session: CaptureSession) -> None:
    session.sample_id = session.sample_id or SAMPLE_ID


def start_fake_sync(db: Path) -> str:
    server = FakeSyncServer(db, device_id=DEVICE_ID, token=DEFAULT_TOKEN)
    runner = uvicorn.Server(
        uvicorn.Config(server.asgi(), host="127.0.0.1", port=0, log_level="warning")
    )
    threading.Thread(target=runner.run, daemon=True).start()
    deadline = time.monotonic() + 10
    while not runner.started:
        if time.monotonic() > deadline:
            raise RuntimeError("fake sync server did not start")
        time.sleep(0.01)
    return f"http://127.0.0.1:{runner.servers[0].sockets[0].getsockname()[1]}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8011)
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="gv-e2e-"))
    data_dir = root / "data"
    data_dir.mkdir()
    identity.save(data_dir, identity.Credential.parse(DEVICE_ID, DEFAULT_TOKEN))
    settings = Settings(
        env="test",
        port=args.port,
        data_dir=data_dir,
        capture_backend="replay",
        replay_manifest=write_synthetic_manifest(root / "replay", count=3),
        sync_url=start_fake_sync(root / "fake-sync.sqlite3"),
        sync_backoff_base_seconds=0.2,
        sync_backoff_cap_seconds=1,
        training_sample_id=SAMPLE_ID,
    )
    app = create_app(settings)

    def reset() -> None:
        with app.state.backend.locked(wait=True), Db(app.state.engine) as db:
            for model in (SyncOutbox, ImagePair, CaptureSession):
                db.execute(delete(model))
            db.commit()
        identity.clear_region(data_dir)

    def press() -> None:
        app.state.backend.press_button()

    # First, so the static kiosk mount at "/" never shadows them.
    for path, endpoint in (("/__e2e/reset", reset), ("/__e2e/press", press)):
        app.router.routes.insert(0, APIRoute(path, endpoint, methods=["POST"], status_code=204))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
