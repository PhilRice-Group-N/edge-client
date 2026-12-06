import pytest
from fastapi.testclient import TestClient

from edge.app import create_app
from edge.settings import Settings


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(kiosk_dist_dir=tmp_path / "missing"))
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client
