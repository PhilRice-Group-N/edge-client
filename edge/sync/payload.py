"""The ``capture_pair_upload`` request for api-server ``POST /v1/edge/sync`` (EDGE-M2-02 #13).

Mirrors api-server ``app/domain/sync_contract.py`` at ``5d3fe6b`` (provisional, not frozen):
``payload_sha256 = sha256(canonical_json({event_type, payload}))`` with the core's canonical
JSON (sorted keys, compact, UTF-8 unescaped), UUIDs as lowercase strings, aware datetimes in
UTC with a ``Z`` suffix, and no floats. ``tests/test_sync_contract.py`` checks it against the
server's vector.
"""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid5

from grainvision_core import canonical_json_bytes

from edge.sessions import TRAINING_SESSION_ID
from edge.storage.models import CaptureSession, ImagePair

EVENT_TYPE = "capture_pair_upload"


def _normalize(value: object) -> object:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        utc = value.astimezone(UTC)
        spec = "microseconds" if utc.microsecond else "seconds"
        return utc.isoformat(timespec=spec).replace("+00:00", "Z")
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_normalize(item) for item in value]
    if isinstance(value, float):
        raise ValueError("floats are forbidden in edge sync payloads")
    return value


def event_digest(event_type: str, payload: dict) -> str:
    event = {"event_type": event_type, "payload": _normalize(payload)}
    return hashlib.sha256(canonical_json_bytes(event)).hexdigest()


def request_body(idempotency_key: str, payload: dict) -> tuple[str, str]:
    """The exact request body every retry sends, and the ``payload_sha256`` it carries."""
    digest = event_digest(EVENT_TYPE, payload)
    body = {
        "event_type": EVENT_TYPE,
        "idempotency_key": idempotency_key,
        "payload_sha256": digest,
        "payload": _normalize(payload),
    }
    return canonical_json_bytes(body).decode(), digest


def capture_pair_payload(session: CaptureSession, pair: ImagePair, device_id: str) -> dict:
    """Map a stored pair to the server's ``EdgePayload``. Raises ``ValueError`` if it cannot."""
    if pair.sample_id is None:
        raise ValueError("the pair has no sample")
    if pair.position is None:
        raise ValueError("the pair has no slot")
    session_id = session.id
    if session.id == TRAINING_SESSION_ID:
        # The local training session is shared by every device and sample; the server keys a
        # session to one device, sample, source and start time, so each combination gets its own
        # stable id. The start time keeps a recreated data dir (slots from 1 again) off old slots.
        started = session.created_at.astimezone(UTC).isoformat()
        name = f"{device_id}:{pair.sample_id}:{pair.capture_source}:{started}"
        session_id = uuid5(TRAINING_SESSION_ID, name)
    gain = pair.analogue_gain
    telemetry = {
        "exposure_us": pair.exposure_us,
        # The server forbids floats: the gain travels in thousandths.
        "analogue_gain_milli": None if gain is None else round(gain * 1000),
        "illumination": pair.illumination,
        # The payload has no synthetic flag of its own, so the label travels here.
        "is_synthetic": pair.is_synthetic,
        # The edge verdict travels with the pair, so a flagged pair never syncs as passed.
        "edge_qc": {"status": pair.qc_status, "causes": (pair.qc_flags or {}).get("causes", [])},
    }
    return {
        "session_id": session_id,
        "sample_id": pair.sample_id,
        "device_id": UUID(device_id),
        "capture_source": pair.capture_source,
        "session_started_at": session.created_at,
        "image_pair_id": pair.id,
        "frame_index": pair.position - 1,
        "captured_at": pair.captured_at,
        "pairing_method": "sequential_capture",
        "camera_telemetry": {k: v for k, v in telemetry.items() if v is not None},
        "rgb_sha256": pair.rgb_sha256,
        "nir_sha256": pair.nir_sha256,
    }


def stored_body_problem(body: str, payload_sha256: str) -> str:
    """Why a stored body does not match its digest, or ``""``; for ``edge.storage.check``."""
    try:
        document = json.loads(body)
        digest = event_digest(document["event_type"], document["payload"])
    except (ValueError, KeyError, TypeError):
        return "body is not a sync request"
    if digest != payload_sha256 or document.get("payload_sha256") != payload_sha256:
        return "body does not match payload_sha256"
    return ""
