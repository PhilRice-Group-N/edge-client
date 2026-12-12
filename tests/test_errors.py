import re
from pathlib import Path

from edge.api.local.errors import ServiceErrorCode
from edge.app import create_app
from edge.settings import Settings


def test_codes_match_typescript():
    source = Path("kiosk-ui/src/services/types.ts").read_text()
    union = re.search(r"export type ServiceErrorCode = ([^\n]+)", source).group(1)
    assert set(re.findall(r"'([^']+)'", union)) == {code.value for code in ServiceErrorCode}


def test_envelopes_and_unknown_paths(client):
    for method in (client.get, client.post):
        response = method("/local/x")
        assert response.status_code == 404
        assert response.json() == {"error": {"code": "not_found", "message": "Not found"}}
    response = client.get("/local/sessions")
    assert response.status_code == 405
    assert response.json() == {"error": {"code": "invalid", "message": "Invalid request"}}
    assert response.headers["allow"] == "POST"


def test_unhandled_exception_is_sanitized(tmp_path):
    from fastapi.testclient import TestClient

    app = create_app(Settings(kiosk_dist_dir=tmp_path / "missing", data_dir=tmp_path / "data"))

    @app.get("/local/boom")
    def boom():
        raise RuntimeError("private traceback value")

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        response = client.get("/local/boom")
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "unreachable", "message": "Edge service unavailable"}
    }


def test_validation_does_not_echo_input(client):
    response = client.post("/local/device/claim", json={"deviceId": "SENTINEL-invalid-id"})
    assert response.status_code == 422
    assert "SENTINEL" not in response.text
