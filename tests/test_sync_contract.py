"""Edge sync against api-server's own vector (EDGE-M2-02 #13).

``tests/contracts/edge_sync_vectors.json`` is copied byte for byte from api-server at the
commit in ``tests/contracts/SOURCE_COMMIT`` (provisional BE-M4-02 contract, not frozen). Field
sets below mirror api-server ``app/schemas/edge.py`` (``EdgeSyncRequest``, ``EdgePayload``,
``SyncReceipt``), which forbid extra keys.
"""

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from grainvision_core import canonical_json_bytes

from edge.sessions import TRAINING_SESSION_ID
from edge.storage.check import stored_body_problem
from edge.storage.models import CaptureSession, ImagePair
from edge.sync.client import Outcome, SyncClient
from edge.sync.fake_server import PAYLOAD_KEYS, REQUEST_KEYS
from edge.sync.payload import EVENT_TYPE, capture_pair_payload, event_digest, request_body

VECTOR = json.loads((Path(__file__).parent / "contracts" / "edge_sync_vectors.json").read_bytes())
SERVER_REQUEST_KEYS = {"event_type", "idempotency_key", "payload_sha256", "payload"}
SERVER_PAYLOAD_KEYS = {
    "session_id", "sample_id", "device_id", "capture_source", "session_started_at",
    "image_pair_id", "frame_index", "captured_at", "pairing_method", "camera_telemetry",
    "rgb_sha256", "nir_sha256",
}  # fmt: skip
DEVICE = VECTOR["payload"]["device_id"]


def stored_pair(**overrides) -> tuple[CaptureSession, ImagePair]:
    session = CaptureSession(
        id=UUID(VECTOR["payload"]["session_id"]),
        name="Plot 4",
        storage_label="plot-4",
        sample_id=UUID(VECTOR["payload"]["sample_id"]),
        created_at=datetime(2026, 12, 12, 4, 0, tzinfo=UTC),
    )
    values = {
        "id": UUID(VECTOR["payload"]["image_pair_id"]),
        "session_id": session.id,
        "sample_id": session.sample_id,
        "capture_source": "dataset_replay",
        "is_synthetic": True,
        "rgb_sha256": "a" * 64,
        "nir_sha256": "b" * 64,
        "exposure_us": 10_000,
        "analogue_gain": 1.5,
        "illumination": "white",
        "qc_status": "flagged",
        "qc_flags": {"causes": ["qc_not_evaluated"], "thresholds": {"x": 0.5}},
        "captured_at": datetime(2026, 12, 12, 4, 0, 1, 250000, tzinfo=UTC),
        "position": 1,
    }
    return session, ImagePair(**(values | overrides))


def test_canonical_json_and_digest_match_the_server_vector():
    event = {"event_type": VECTOR["event_type"], "payload": VECTOR["payload"]}
    assert canonical_json_bytes(event).decode() == VECTOR["canonical_json"]
    assert event_digest(VECTOR["event_type"], VECTOR["payload"]) == VECTOR["payload_sha256"]


def test_the_request_body_carries_the_vector_digest_and_only_the_server_keys():
    body, digest = request_body("vector-1", VECTOR["payload"])
    document = json.loads(body)
    assert digest == VECTOR["payload_sha256"] == document["payload_sha256"]
    assert set(document) == SERVER_REQUEST_KEYS == REQUEST_KEYS
    assert document["event_type"] == EVENT_TYPE == VECTOR["event_type"]
    assert document["payload"] == VECTOR["payload"]
    assert stored_body_problem(body, digest) == ""
    assert stored_body_problem(body, "0" * 64) != ""


def test_the_vector_receipt_is_acknowledged():
    receipt = VECTOR["receipt"]
    body, digest = request_body(receipt["idempotency_key"], VECTOR["payload"])
    client = SyncClient(
        "http://127.0.0.1:9",
        device_id=DEVICE,
        device_token="token",
        transport=httpx.MockTransport(lambda r: httpx.Response(201, json=receipt)),
    )
    try:
        result = client.post_sync(
            body=body,
            idempotency_key=receipt["idempotency_key"],
            payload_sha256=digest,
            image_pair_id=receipt["image_pair_id"],
        )
    finally:
        client.close()
    assert (result.outcome, result.detail) == (Outcome.ACK, "committed")


def test_a_stored_pair_maps_to_the_server_payload():
    session, pair = stored_pair()
    payload = capture_pair_payload(session, pair, DEVICE)
    assert set(payload) == SERVER_PAYLOAD_KEYS == PAYLOAD_KEYS
    body, _ = request_body(f"capture_pair_upload:{pair.id}", payload)
    sent = json.loads(body)["payload"]
    assert sent == {
        "session_id": VECTOR["payload"]["session_id"],
        "sample_id": VECTOR["payload"]["sample_id"],
        "device_id": DEVICE,
        "capture_source": "dataset_replay",
        "session_started_at": "2026-12-12T04:00:00Z",
        "image_pair_id": VECTOR["payload"]["image_pair_id"],
        "frame_index": 0,
        "captured_at": "2026-12-12T04:00:01.250000Z",
        "pairing_method": "sequential_capture",
        "camera_telemetry": {
            "exposure_us": 10_000,
            "analogue_gain_milli": 1500,  # no floats on the wire
            "illumination": "white",
            "is_synthetic": True,
            "edge_qc": {"status": "flagged", "causes": ["qc_not_evaluated"]},
        },
        "rgb_sha256": "a" * 64,
        "nir_sha256": "b" * 64,
    }


def test_times_are_utc_with_a_z_suffix():
    manila = timezone(timedelta(hours=8))
    session, pair = stored_pair(captured_at=datetime(2026, 12, 12, 12, 0, 1, tzinfo=manila))
    body, _ = request_body("k", capture_pair_payload(session, pair, DEVICE))
    assert json.loads(body)["payload"]["captured_at"] == "2026-12-12T04:00:01Z"


def test_floats_are_refused_before_anything_is_stored():
    with pytest.raises(ValueError, match="floats"):
        request_body("k", VECTOR["payload"] | {"camera_telemetry": {"gain": 1.5}})


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [("sample_id", None, "no sample"), ("position", None, "slot"), ("position", 0, "slot")],
)
def test_a_pair_without_a_sample_or_slot_cannot_be_mapped(field, value, reason):
    session, pair = stored_pair(**{field: value})
    with pytest.raises(ValueError, match=reason):
        capture_pair_payload(session, pair, DEVICE)


def test_training_pairs_get_a_stable_server_session_per_device_sample_source_and_start():
    def server_session(device=DEVICE, **changes):
        session, pair = stored_pair(session_id=TRAINING_SESSION_ID)
        session.id = TRAINING_SESSION_ID
        for name, value in changes.items():
            setattr(session if name == "created_at" else pair, name, value)
        return capture_pair_payload(session, pair, device)["session_id"]

    first = server_session()
    assert first == server_session()  # stable across retries and restarts
    assert first != TRAINING_SESSION_ID  # never the id every device shares
    assert server_session(device="10000000-0000-4000-8000-0000000000ff") != first
    assert server_session(sample_id=UUID(int=7)) != first
    assert server_session(capture_source="legacy_rpi_noir") != first
    # A recreated data directory restarts slots at 1, so it must not reuse the old session.
    assert server_session(created_at=datetime(2027, 1, 1, tzinfo=UTC)) != first
