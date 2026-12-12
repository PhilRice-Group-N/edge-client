"""Capture QC (EDGE-M1-04 #7): parity with the pinned core, adapter edges and failure paths."""

import inspect
import struct
from pathlib import Path

import cv2
import grainvision_core
import numpy as np
import pytest
from grainvision_core.qc import evaluate_capture_qc
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from edge.qc import THRESHOLDS, CoreCaptureQc
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.sync.fake_server import DEFAULT_DEVICE_ID
from edge.sync.payload import capture_pair_payload
from tests.qc_support import FakeCaptureQc
from tests.test_routes import new_session

CORE_VERSION = "0.1.0"
CORE_WHEEL_SHA256 = "8f8544c594f4045efd2c691be1231165f78405505514d43f2c9599b5042c344f"


def qc(rgb: bytes, nir: bytes, source: str = "pi5_conveyor_v2"):
    return CoreCaptureQc().evaluate(rgb, nir, capture_source=source)


def png(image: np.ndarray | None) -> bytes:
    if image is None:
        return b""  # a missing channel
    ok, data = cv2.imencode(".png", image)
    assert ok
    return data.tobytes()


def exif_rotated_jpeg(image: np.ndarray) -> bytes:
    """A JPEG whose EXIF says "rotate 90°" (Orientation 6)."""
    data = cv2.imencode(".jpg", image)[1].tobytes()
    entry = struct.pack("<HHIHH", 0x0112, 3, 1, 6, 0)
    app1 = b"Exif\x00\x00II*\x00" + struct.pack("<IH", 8, 1) + entry + struct.pack("<I", 0)
    return data[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + data[2:]


def sharp_bgr() -> np.ndarray:
    # The core's own QC test frame (ai-model tests/test_registration_and_4ch.py at v0.1.0).
    image = np.zeros((128, 128, 3), dtype=np.uint8)
    cv2.rectangle(image, (30, 30), (95, 95), (200, 200, 200), -1)
    cv2.circle(image, (64, 64), 18, (40, 40, 40), -1)
    return image


def golden_cases() -> dict[str, tuple[np.ndarray, np.ndarray | None]]:
    rgb = sharp_bgr()
    nir = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY)
    over_nir = nir.copy()
    over_nir[:80, :] = 255
    flat = np.full((128, 128, 3), 128, dtype=np.uint8)
    return {
        "sharp": (rgb, nir),
        "nir_overexposed": (rgb, over_nir),
        "missing_nir": (rgb, None),
        "legacy_3ch_nir": (rgb, rgb),
        "blurry": (flat, flat[:, :, 0]),
        "blank": (np.zeros_like(rgb), np.zeros_like(nir)),
        "rgb_overexposed": (np.full_like(rgb, 255), nir),
        "dimension_mismatch": (rgb, nir[:64]),
    }


def assert_matches_core(edge, core):
    assert edge.status == ("passed" if core.passed else "failed")
    assert edge.report["core_flags"] == list(core.flags)
    assert edge.report["metrics"] == {
        "laplacian_var_rgb": core.laplacian_var_rgb,
        "laplacian_var_nir": core.laplacian_var_nir,
        "clipped_high_frac_rgb": core.clipped_high_frac_rgb,
        "clipped_low_frac_rgb": core.clipped_low_frac_rgb,
        "clipped_high_frac_nir": core.clipped_high_frac_nir,
    }


@pytest.mark.parametrize("name", list(golden_cases()))
def test_edge_qc_equals_the_core_on_its_golden_frames(name):
    rgb, nir = golden_cases()[name]
    # The core with its own defaults, so any edge-side threshold drift fails here.
    core = evaluate_capture_qc(rgb, nir, require_nir=True)
    edge = qc(png(rgb), png(nir))
    assert_matches_core(edge, core)
    assert edge.report["core_version"] == CORE_VERSION


def test_recorded_thresholds_are_the_cores_defaults():
    defaults = inspect.signature(evaluate_capture_qc).parameters
    assert THRESHOLDS == {name: defaults[name].default for name in THRESHOLDS}


def test_golden_frames_keep_the_cores_own_verdicts():
    cases = {name: tuple(map(png, pair)) for name, pair in golden_cases().items()}
    assert qc(*cases["sharp"]).status == "passed"
    over = qc(*cases["nir_overexposed"])
    assert over.status == "failed" and "nir_overexposed" in over.causes
    missing = qc(*cases["missing_nir"])
    assert (missing.status, missing.causes) == ("failed", ("nir_missing",))
    assert missing.report["metrics"]["laplacian_var_rgb"] > 0  # RGB was still checked


def test_the_pinned_core_is_the_one_installed():
    assert grainvision_core.__version__ == CORE_VERSION
    lock = (Path(__file__).parents[1] / "requirements.lock").read_text()
    assert f"grainvision-core=={CORE_VERSION} \\\n    --hash=sha256:{CORE_WHEEL_SHA256}" in lock


def test_exif_orientation_is_ignored_on_both_channels():
    wide = cv2.resize(sharp_bgr(), (128, 64))
    data = exif_rotated_jpeg(wide)
    flags = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION
    stored = cv2.imdecode(np.frombuffer(data, np.uint8), flags)
    assert stored.shape == (64, 128, 3)
    edge = qc(data, data)
    assert "nir_dimension_mismatch" not in edge.causes
    assert_matches_core(edge, evaluate_capture_qc(stored, stored, require_nir=True))


def test_unevaluable_pairs_are_flagged_or_failed_never_passed():
    rgb = png(sharp_bgr())
    nir16 = png(np.full((128, 128), 30000, dtype=np.uint16))
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    assert qc(svg, svg).causes == ("qc_not_evaluated", "synthetic_placeholder")
    flagged = qc(rgb, nir16)
    assert (flagged.status, flagged.causes) == (
        "flagged",
        ("qc_not_evaluated", "unsupported_nir_bit_depth"),
    )
    assert flagged.report["evaluated"] is False
    for pair, causes in [
        ((svg, b""), ("rgb_undecodable",)),  # one placeholder does not make a synthetic pair
        ((b"junk", rgb), ("rgb_undecodable",)),
        ((rgb, b"junk"), ("nir_undecodable",)),
        ((b"junk", b"junk"), ("rgb_undecodable", "nir_undecodable")),
        ((b"", rgb), ("invalid_or_missing_rgb",)),  # missing RGB: the core's own flag
        ((b"", nir16), ("invalid_or_missing_rgb",)),  # ...even beside an unevaluable NIR
    ]:
        result = qc(*pair)
        assert (result.status, result.causes) == ("failed", causes)


def test_replayed_jpeg_is_flagged_as_lossy_like_api_server():
    jpeg = cv2.imencode(".jpg", sharp_bgr())[1].tobytes()
    assert qc(jpeg, jpeg).status == "passed"
    replayed = qc(jpeg, jpeg, "dataset_replay")
    assert (replayed.status, replayed.causes) == ("flagged", ("lossy_archival_jpeg",))
    blank = cv2.imencode(".jpg", np.zeros((128, 128, 3), np.uint8))[1].tobytes()
    failed = qc(blank, blank, "dataset_replay")
    assert failed.status == "failed" and failed.causes[-1] == "lossy_archival_jpeg"
    assert qc(png(sharp_bgr()), png(sharp_bgr()), "dataset_replay").status == "passed"


def test_rgba_nir_is_checked_as_its_colour_channels():
    rgb = sharp_bgr()
    rgba = cv2.cvtColor(rgb, cv2.COLOR_BGR2BGRA)
    assert qc(png(rgb), png(rgba)).report == qc(png(rgb), png(rgb)).report


def counts(client) -> tuple[int, int, int]:
    blobs = [p for p in (client.app.state.blobs.root / "sha256").rglob("*") if p.is_file()]
    with Db(client.app.state.engine) as db:
        pairs = db.scalar(select(func.count()).select_from(ImagePair))
        outbox = db.scalar(select(func.count()).select_from(SyncOutbox))
    return pairs, outbox, len(blobs)


@pytest.mark.parametrize("training", [False, True])
def test_a_failed_pair_is_rejected_and_nothing_is_stored(client, training):
    path = "/local/training/pairs" if training else f"/local/sessions/{new_session(client)}/pairs"
    client.app.state.qc = FakeCaptureQc("failed", "rgb_blurry", "nir_overexposed")
    response = client.post(path)
    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "capture_qc_failed",
            "message": "Capture QC failed: rgb_blurry, nir_overexposed",
        }
    }
    assert counts(client) == (0, 0, 0)
    client.app.state.qc = FakeCaptureQc("passed")  # the lock was released
    assert client.post(path).status_code == 201
    assert counts(client)[:2] == (1, 1)


def test_stored_pairs_carry_their_qc_verdict_into_the_outbox(client):
    client.app.state.qc = FakeCaptureQc("flagged", "qc_not_evaluated")
    assert client.post("/local/training/pairs").status_code == 201
    with Db(client.app.state.engine) as db:
        pair = db.scalars(select(ImagePair)).one()
        outbox = db.scalars(select(SyncOutbox)).one()
        session = db.get_one(CaptureSession, pair.session_id)
        payload = capture_pair_payload(session, pair, DEFAULT_DEVICE_ID)
    assert (pair.qc_status, pair.qc_flags["causes"]) == ("flagged", ["qc_not_evaluated"])
    assert outbox.image_pair_id == pair.id
    assert payload["camera_telemetry"]["edge_qc"] == {
        "status": "flagged",
        "causes": ["qc_not_evaluated"],
    }


def test_simulated_captures_go_through_the_core_and_are_flagged(client):
    assert isinstance(client.app.state.qc, CoreCaptureQc)
    assert client.post("/local/training/pairs").status_code == 201
    with Db(client.app.state.engine) as db:
        pair = db.scalars(select(ImagePair)).one()
    assert pair.qc_status == "flagged"
    assert pair.qc_flags["causes"] == ["qc_not_evaluated", "synthetic_placeholder"]
    assert pair.qc_flags["thresholds"]["status"] == "provisional"
