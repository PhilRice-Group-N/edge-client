import pytest
from pydantic import TypeAdapter

from edge.api.local.fixtures import FIXTURE_MODELS
from edge.api.local.operations import EDGE_SERVICES_MAPPING

REQUESTS = {
    "device.register": {"regionId": "region-3"},
    "device.claim": {"deviceId": "6D6D7340-0786-4438-AFAE-0C85246DF650"},
    "capture.capturePair": {},
    "sessions.create": {
        "operatorName": "  Operator  ",
        "name": "  Example  ",
        "variety": "  Rice  ",
    },
    "settings.saveConfig": {"edgeMode": "training"},
}
STATUS = {
    "device.register": 201,
    "capture.capturePair": 201,
    "sessions.create": 201,
    "training.capturePair": 201,
    "device.reset": 204,
    "sessions.discard": 204,
    "settings.saveConfig": 204,
}
PATH_IDS = {"sessionId": "fixture-session-1", "pairId": "fixture-pair-1"}


@pytest.mark.parametrize(
    "operation", [row for row in EDGE_SERVICES_MAPPING if row.transport == "http"]
)
def test_operation_success(client, operation):
    path = operation.path.format(**PATH_IDS)
    response = client.request(
        operation.method.upper(),
        path,
        json=REQUESTS.get(operation.service)
        if operation.method in {"post", "patch"} and operation.service in REQUESTS
        else None,
    )
    assert response.status_code == STATUS.get(operation.service, 200), (
        operation.service,
        response.text,
    )
    assert response.headers["X-GrainVision-Fixture"] == "synthetic"
    if response.status_code != 204:
        model = FIXTURE_MODELS[operation.operation_id]
        TypeAdapter(model).validate_python(response.json())
    else:
        assert not response.content


@pytest.mark.parametrize(
    "method,path,data,status,code",
    [
        ("post", "/local/sessions/unknown/pairs", {}, 404, "not_found"),
        ("post", "/local/sessions/unknown/submit", None, 409, "invalid"),
        ("post", "/local/device/claim", {"deviceId": "nope"}, 422, "invalid"),
        (
            "post",
            "/local/device/claim",
            {"deviceId": "00000000-0000-0000-0000-000000000000"},
            404,
            "not_found",
        ),
        (
            "post",
            "/local/sessions",
            {"operatorName": None, "name": " ", "variety": None},
            422,
            "invalid",
        ),
        ("post", "/local/device/register", {"regionId": "region-99"}, 422, "invalid"),
        ("patch", "/local/settings/config", {"surprise": 1}, 422, "invalid"),
        ("delete", "/local/sessions/bad.id", None, 422, "invalid"),
    ],
)
def test_error_paths(client, method, path, data, status, code):
    response = client.request(method.upper(), path, json=data)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_capture_replace_and_append(client):
    base = "/local/sessions/fixture-session-1/pairs"
    assert client.post(base, json={"replacePairId": "fixture-pair-1"}).json()["index"] == 1
    assert client.post(base, json={"replacePairId": "unknown"}).json()["index"] == 2
    assert client.post(base, json={}).json()["index"] == 2


def test_delete_pair_and_discard(client):
    base = "/local/sessions/fixture-session-1/pairs/"
    assert client.delete(base + "fixture-pair-1").json()["pairs"] == []
    assert len(client.delete(base + "other-pair").json()["pairs"]) == 1
    assert client.delete("/local/sessions/any-session").status_code == 204


def test_claim_normalizes_and_create_trims(client):
    claim = client.post(
        "/local/device/claim", json={"deviceId": "  6D6D7340-0786-4438-AFAE-0C85246DF650  "}
    )
    assert claim.status_code == 200
    assert claim.json()["id"] == "6d6d7340-0786-4438-afae-0c85246df650"
    created = client.post("/local/sessions", json=REQUESTS["sessions.create"]).json()
    assert (created["name"], created["operatorName"], created["variety"]) == (
        "Example",
        "Operator",
        "Rice",
    )
    assert created["storageLabel"].startswith("Rice_")


@pytest.mark.parametrize(
    "device_id",
    [
        "{6d6d7340-0786-4438-afae-0c85246df650}",
        "6d6d734007864438afae0c85246df650",
        "urn:uuid:6d6d7340-0786-4438-afae-0c85246df650",
    ],
)
def test_claim_rejects_noncanonical_uuid(client, device_id):
    response = client.post("/local/device/claim", json={"deviceId": device_id})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid"
