from collections.abc import Mapping

from edge.api.local.operations import EDGE_SERVICES_MAPPING
from tests.test_routes import REQUESTS, capture, new_session


def keys(value):
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield key
            yield from keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys(item)


def test_secret_never_echoes(client):
    sentinel = "SENTINEL-not-a-real-secret-7f3a"
    saved = client.patch("/local/settings/config", json={"deviceSecret": sentinel})
    assert saved.status_code == 204
    session_id = new_session(client)
    path_ids = {"sessionId": session_id, "pairId": capture(client, session_id).json()["id"]}
    for operation in EDGE_SERVICES_MAPPING:
        if operation.transport != "http":
            continue
        path = operation.path.format(**path_ids)
        body = (
            REQUESTS.get(operation.service, {}) if operation.method in {"post", "patch"} else None
        )
        response = client.request(operation.method.upper(), path, json=body)
        assert sentinel not in response.text + str(response.headers)
        if response.content and response.headers.get("content-type", "").startswith(
            "application/json"
        ):
            assert all(
                key == "deviceSecretSet"
                or ("secret" not in key.lower() and "token" not in key.lower())
                for key in keys(response.json())
            )
    for invalid in ("", "x" * 257):
        response = client.patch("/local/settings/config", json={"deviceSecret": invalid})
        assert response.status_code == 422
        assert invalid not in response.text if invalid else True


def test_host_and_cors(client):
    assert client.get("/local/health", headers={"Host": "evil.example"}).status_code == 400
    response = client.get("/local/health", headers={"Origin": "http://evil.example"})
    assert "Access-Control-Allow-Origin" not in response.headers
