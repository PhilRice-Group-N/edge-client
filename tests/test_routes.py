from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from edge.api.local.fixtures import FIXTURE_MODELS
from edge.api.local.operations import EDGE_SERVICES_MAPPING
from edge.app import REAL_DATA_PATHS, create_app
from edge.sessions import TRAINING_SESSION_ID
from edge.settings import Settings
from edge.storage.models import ImagePair, SyncOutbox
from edge.sync.fake_server import DEFAULT_DEVICE_ID

REQUESTS = {
    "device.register": {"regionId": "region-3"},
    "device.claim": {"deviceId": "6D6D7340-0786-4438-AFAE-0C85246DF650"},
    "capture.capturePair": {},
    "sessions.create": {
        "operatorName": "  Operator  ",
        "name": "  Example  ",
        "variety": "  Rice  ",
        "sampleId": "5a3b1e00-0000-4000-8000-000000000001",
    },
    "settings.saveConfig": {"edgeMode": "training"},
}
STATUS = {
    "device.register": 201,
    "device.claim": 409,  # credentials are enrolled at the console, never through the kiosk
    "capture.capturePair": 201,
    "sessions.create": 201,
    "training.capturePair": 201,
    "device.reset": 204,
    "sessions.discard": 204,
    "settings.saveConfig": 204,
}


def new_session(client) -> str:
    return client.post("/local/sessions", json=REQUESTS["sessions.create"]).json()["id"]


def capture(client, session_id, replace=None):
    body = {"replacePairId": replace} if replace else {}
    return client.post(f"/local/sessions/{session_id}/pairs", json=body)


@pytest.mark.parametrize(
    "operation", [row for row in EDGE_SERVICES_MAPPING if row.transport == "http"]
)
def test_operation_success(client, operation):
    session_id = new_session(client)
    path_ids = {"sessionId": session_id, "pairId": capture(client, session_id).json()["id"]}
    path = operation.path.format(**path_ids)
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
    # sync.status reports the real outbox, so it carries no fixture marker.
    expected = None if operation.path in REAL_DATA_PATHS else "synthetic"
    assert response.headers.get("X-GrainVision-Fixture") == expected
    if response.status_code >= 400:
        assert response.json()["error"]["code"] == "invalid"
    elif response.status_code != 204:
        # sync.status has no fixture; its shape is covered in test_sync_status.py.
        if operation.operation_id in FIXTURE_MODELS:
            TypeAdapter(FIXTURE_MODELS[operation.operation_id]).validate_python(response.json())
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


def test_capture_append_replace_and_delete_renumber(client):
    session_id = new_session(client)
    first, second, third = (capture(client, session_id).json() for _ in range(3))
    assert [first["index"], second["index"], third["index"]] == [1, 2, 3]
    retake = capture(client, session_id, replace=second["id"]).json()
    assert (retake["index"], retake["source"]) == (2, "synthetic")
    assert retake["id"] != second["id"]
    assert capture(client, session_id, replace=str(uuid4())).json()["index"] == 4
    pairs = client.delete(f"/local/sessions/{session_id}/pairs/{first['id']}").json()["pairs"]
    assert [p["index"] for p in pairs] == [1, 2, 3]
    assert [p["id"] for p in pairs][:2] == [retake["id"], third["id"]]
    unchanged = client.delete(f"/local/sessions/{session_id}/pairs/not-a-pair").json()["pairs"]
    assert unchanged == pairs


def test_submit_releases_held_pairs_and_closes_the_session(client):
    session_id = new_session(client)
    assert client.post(f"/local/sessions/{session_id}/submit").status_code == 409  # no pairs
    pair_id = capture(client, session_id).json()["id"]
    with Db(client.app.state.engine) as db:
        assert db.scalar(select(SyncOutbox.next_attempt_at)) is None  # held until submit
    assert client.post(f"/local/sessions/{session_id}/submit").json() == {
        "queuedPairs": 1,
        "step": "queued",
    }
    with Db(client.app.state.engine) as db:
        assert db.scalar(select(SyncOutbox.next_attempt_at)) is not None
    assert client.post(f"/local/sessions/{session_id}/submit").status_code == 409
    assert capture(client, session_id).status_code == 409
    assert client.delete(f"/local/sessions/{session_id}/pairs/{pair_id}").status_code == 409
    assert client.delete(f"/local/sessions/{session_id}").status_code == 204
    # Discard keeps a submitted session: its pairs are queued for sync.
    assert client.delete(f"/local/sessions/{session_id}/pairs/{pair_id}").status_code == 409


def test_discard_deletes_an_unsubmitted_session(client):
    session_id = new_session(client)
    capture(client, session_id)
    assert client.delete(f"/local/sessions/{session_id}").status_code == 204
    assert capture(client, session_id).status_code == 404
    assert client.get("/local/settings/local-stats").json() == {"pairsOnDisk": 0}
    assert client.delete(f"/local/sessions/{session_id}").status_code == 204


def test_capture_while_locked_is_busy(client):
    session_id = new_session(client)
    with client.app.state.backend.locked():
        response = capture(client, session_id)
        assert client.post("/local/training/pairs").status_code == 504
    assert (response.status_code, response.json()["error"]["code"]) == (409, "invalid")
    assert capture(client, session_id).status_code == 201


def test_training_capture_stats_and_hidden_session(client):
    assert client.get("/local/training/stats").json() == {
        "captured": 0,
        "savedForExport": 0,
        "last": None,
    }
    pairs = [client.post("/local/training/pairs").json() for _ in range(2)]
    assert [p["index"] for p in pairs] == [1, 2]
    stats = client.get("/local/training/stats").json()
    assert (stats["captured"], stats["last"]) == (2, pairs[1]["capturedAt"])
    assert client.get("/local/settings/local-stats").json() == {"pairsOnDisk": 2}
    training = str(TRAINING_SESSION_ID)
    assert capture(client, training).status_code == 404
    assert client.post(f"/local/sessions/{training}/submit").status_code == 409
    assert client.delete(f"/local/sessions/{training}").status_code == 204
    assert client.get("/local/training/stats").json()["captured"] == 2


def test_media_serves_the_stored_synthetic_blob(client):
    pair = capture(client, new_session(client)).json()
    response = client.get(pair["nirUrl"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in response.headers["content-security-policy"]
    assert b"SYNTHETIC NIR" in response.content
    assert client.get(f"/local/media/pairs/{uuid4()}/rgb").status_code == 404
    assert client.get("/local/media/pairs/fixture-pair-1/rgb").status_code == 404


def test_button_events_follow_the_cursor(client):
    assert client.get("/local/capture/button-events").json() == {"events": [], "cursor": 0}
    client.app.state.backend.press_button()
    client.app.state.backend.press_button()
    body = client.get("/local/capture/button-events?after=0").json()
    assert ([e["id"] for e in body["events"]], body["cursor"]) == ([1, 2], 2)
    assert client.get("/local/capture/button-events?after=2").json()["events"] == []
    # A cursor from before a restart starts over instead of hiding new presses.
    assert len(client.get("/local/capture/button-events?after=9").json()["events"]) == 2


def test_button_events_keep_a_bounded_history_with_stable_ids(client):
    from edge.hal import PRESS_HISTORY

    for _ in range(PRESS_HISTORY + 5):
        client.app.state.backend.press_button()
    body = client.get("/local/capture/button-events?after=0").json()
    ids = [e["id"] for e in body["events"]]
    assert (len(ids), ids[0], ids[-1], body["cursor"]) == (
        PRESS_HISTORY,
        6,
        PRESS_HISTORY + 5,
        PRESS_HISTORY + 5,
    )
    after = PRESS_HISTORY + 3
    assert [
        e["id"] for e in client.get(f"/local/capture/button-events?after={after}").json()["events"]
    ] == [PRESS_HISTORY + 4, PRESS_HISTORY + 5]


def test_sessions_and_pairs_persist_across_restart(tmp_path):
    settings = Settings(kiosk_dist_dir=tmp_path / "missing", data_dir=tmp_path / "data")
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        session_id = new_session(client)
        pair = capture(client, session_id).json()
        rgb = client.get(pair["rgbUrl"]).content
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        session = client.delete(f"/local/sessions/{session_id}/pairs/{uuid4()}").json()
        assert [p["id"] for p in session["pairs"]] == [pair["id"]]
        assert client.get(pair["rgbUrl"]).content == rgb
        assert capture(client, session_id).json()["index"] == 2
        assert client.post(f"/local/sessions/{session_id}/submit").json()["queuedPairs"] == 2
        with Db(client.app.state.engine) as db:
            assert db.scalar(select(ImagePair.is_synthetic).limit(1)) is True


def test_registration_is_the_enrolled_device_with_its_region_filter(client):
    assert client.get("/local/device/registration").json() == {"device": None}  # no region yet
    device = client.post("/local/device/register", json={"regionId": "region-3"}).json()
    assert device["id"] == DEFAULT_DEVICE_ID
    assert device["regionId"] == "region-3"
    assert client.get("/local/device/registration").json() == {"device": device}

    assert client.delete("/local/device/registration").status_code == 204
    assert client.get("/local/device/registration").json() == {"device": None}  # region forgotten
    assert client.get("/local/sync/status").json()["device"] == "registered"  # credential kept


def test_config_reflects_the_enrolled_credential(client):
    config = client.get("/local/settings/config").json()
    assert (config["deviceId"], config["deviceSecretSet"]) == (DEFAULT_DEVICE_ID, True)


def test_a_corrupt_region_file_asks_for_the_region_again(client):
    region = client.app.state.settings.data_dir / "identity" / "region.json"
    region.write_text('{"region_')  # e.g. truncated
    assert client.get("/local/device/registration").json() == {"device": None}


def test_register_without_an_enrolled_credential_points_to_the_console(tmp_path):
    app = create_app(Settings(kiosk_dist_dir=tmp_path / "missing", data_dir=tmp_path / "data"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/local/device/register", json=REQUESTS["device.register"])
        assert response.status_code == 409
        assert "python -m edge.identity enroll" in response.json()["error"]["message"]
        assert client.get("/local/device/registration").json() == {"device": None}
        assert client.get("/local/sync/status").json()["device"] == "unregistered"
        assert client.get("/local/settings/config").json()["deviceSecretSet"] is False


def test_claim_is_refused_and_create_trims(client):
    claim = client.post(
        "/local/device/claim", json={"deviceId": "  6D6D7340-0786-4438-AFAE-0C85246DF650  "}
    )
    assert claim.status_code == 409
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


def test_replay_backend_over_http(tmp_path):
    import json

    from edge.hal.replay import write_synthetic_manifest

    manifest = write_synthetic_manifest(tmp_path / "set", count=2)
    data = json.loads(manifest.read_text())
    data["pairs"][1]["synthetic"] = False  # test images remain synthetic; only the flag exercises mapping
    manifest.write_text(json.dumps(data))
    settings = Settings(
        kiosk_dist_dir=tmp_path / "missing",
        data_dir=tmp_path / "data",
        capture_backend="replay",
        replay_manifest=manifest,
    )
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        session_id = new_session(client)
        response = capture(client, session_id)
        assert response.status_code == 201
        assert response.json()["source"] == "synthetic"
        media = client.get(response.json()["rgbUrl"])
        assert media.status_code == 200
        assert b"SYNTHETIC RGB" in media.content
        genuine = capture(client, session_id)
        assert (genuine.status_code, genuine.json()["source"]) == (201, "genuine")
        with Db(client.app.state.engine) as db:
            pair = db.get(ImagePair, UUID(genuine.json()["id"]))
            assert (pair.capture_source, pair.is_synthetic) == ("dataset_replay", False)
        nir = tmp_path / "set" / data["pairs"][0]["nir"]
        nir.write_bytes(nir.read_bytes() + b" tampered")
        failed = capture(client, session_id)
        assert (failed.status_code, failed.json()["error"]["code"]) == (503, "unreachable")
        assert len(client.delete(f"/local/sessions/{session_id}/pairs/x").json()["pairs"]) == 2
