import pytest
from fastapi.testclient import TestClient

from edge import identity
from edge.app import create_app
from edge.settings import Settings
from edge.storage import open_storage
from edge.sync.fake_server import DEFAULT_DEVICE_ID, DEFAULT_TOKEN

TRAINING_SAMPLE_ID = "5a3b1e00-0000-4000-8000-000000000002"  # synthetic


@pytest.fixture
def client(tmp_path):
    """The app with an enrolled device (no sync URL, so no worker)."""
    identity.save(tmp_path / "data", identity.Credential.parse(DEFAULT_DEVICE_ID, DEFAULT_TOKEN))
    settings = Settings(
        kiosk_dist_dir=tmp_path / "missing",
        data_dir=tmp_path / "data",
        training_sample_id=TRAINING_SAMPLE_ID,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


@pytest.fixture
def storage(tmp_path):
    engine, blobs = open_storage(tmp_path / "data")
    yield engine, blobs
    engine.dispose()
