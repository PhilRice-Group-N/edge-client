from fastapi.testclient import TestClient

from edge.app import create_app
from edge.settings import Settings


def test_static_bundle(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>kiosk</html>")
    (dist / "assets" / "app.js").write_text("console.log('fixture')")
    with TestClient(
        create_app(Settings(kiosk_dist_dir=dist)), base_url="http://127.0.0.1"
    ) as client:
        assert client.get("/").text == "<html>kiosk</html>"
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert "javascript" in asset.headers["content-type"]
        assert client.get("/local/health").headers["content-type"].startswith("application/json")
        assert client.get("/local/nope").json()["error"]["code"] == "not_found"
        for path in ("/%2e%2e/pyproject.toml", "/../pyproject.toml"):
            assert "grainvision-edge" not in client.get(path).text


def test_missing_bundle(client):
    response = client.get("/")
    assert response.status_code == 503
    assert "npm ci && npm run build" in response.text
    assert client.get("/local/health").status_code == 200
