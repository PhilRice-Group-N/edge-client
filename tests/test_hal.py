import hashlib
import json
import os
import threading
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from edge import sessions
from edge.capture import capture_pair
from edge.hal import CaptureBackend, CaptureBundle, CaptureBusy, CaptureFailed
from edge.hal.replay import DatasetReplayBackend, write_synthetic_manifest
from edge.hal.simulated import SimulatedBackend
from edge.qc import CoreCaptureQc
from edge.storage.models import ImagePair
from edge.storage.repository import create_session
from tests.qc_support import FakeCaptureQc

QC = CoreCaptureQc()
SAMPLE = uuid4()  # synthetic api-server sample


def edit_manifest(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))
    return path


def test_simulated_pairs_are_synthetic_and_unique():
    backend = SimulatedBackend()
    with backend.capture() as first:
        pass
    with backend.capture() as second:
        pass
    assert (first.is_synthetic, first.capture_source) == (True, "dataset_replay")
    assert b"SYNTHETIC RGB" in first.rgb and b"SYNTHETIC NIR" in first.nir
    assert first.rgb != second.rgb


def test_replay_keeps_original_provenance_and_adds_replay_metadata(tmp_path):
    manifest = write_synthetic_manifest(tmp_path, count=2)
    entries = json.loads(manifest.read_text())["pairs"]
    backend = DatasetReplayBackend(manifest)
    bundles = []
    for _ in range(3):
        with backend.capture() as bundle:
            bundles.append(bundle)
    assert [b.provenance["replay"]["pair_index"] for b in bundles] == [0, 1, 0]  # wraps
    first = bundles[0]
    assert (first.capture_source, first.is_synthetic) == ("dataset_replay", True)
    assert hashlib.sha256(first.rgb).hexdigest() == entries[0]["rgb_sha256"]
    assert first.provenance["original"] == entries[0]["provenance"]
    replay = first.provenance["replay"]
    assert replay["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert (replay["rgb_sha256"], replay["nir_sha256"]) == (
        entries[0]["rgb_sha256"],
        entries[0]["nir_sha256"],
    )


def test_replayed_pair_is_stored_with_its_original_digests(tmp_path, storage):
    engine, blobs = storage
    manifest = write_synthetic_manifest(tmp_path / "set", count=1)
    entry = json.loads(manifest.read_text())["pairs"][0]
    with Db(engine) as db:
        session = create_session(db, name="Replay", storage_label="replay", sample_id=SAMPLE)
        pair, index = capture_pair(db, blobs, DatasetReplayBackend(manifest), QC, session.id)
        assert index == 1
        assert (pair.rgb_sha256, pair.nir_sha256) == (entry["rgb_sha256"], entry["nir_sha256"])
        assert (pair.capture_source, pair.is_synthetic) == ("dataset_replay", True)
        assert pair.provenance["original"] == entry["provenance"]


def test_mixed_replay_stores_each_manifest_source(tmp_path, storage):
    engine, blobs = storage
    manifest = edit_manifest(
        write_synthetic_manifest(tmp_path / "set", count=2),
        lambda data: data["pairs"][1].update(synthetic=False),
    )
    backend = DatasetReplayBackend(manifest)
    with Db(engine) as db:
        session = create_session(db, name="Replay", storage_label="replay", sample_id=SAMPLE)
        pairs = [capture_pair(db, blobs, backend, QC, session.id)[0] for _ in range(2)]
        assert [(p.capture_source, p.is_synthetic) for p in pairs] == [
            ("dataset_replay", True),
            ("dataset_replay", False),
        ]


def test_digest_mismatch_is_rejected_and_nothing_is_stored(tmp_path, storage):
    engine, blobs = storage
    manifest = write_synthetic_manifest(tmp_path / "set", count=2)
    nir = tmp_path / "set" / json.loads(manifest.read_text())["pairs"][0]["nir"]
    nir.write_bytes(nir.read_bytes() + b" tampered")
    backend = DatasetReplayBackend(manifest)
    with Db(engine) as db:
        session = create_session(db, name="Replay", storage_label="replay", sample_id=SAMPLE)
        with pytest.raises(CaptureFailed, match="digest mismatch"):
            capture_pair(db, blobs, backend, QC, session.id)
        assert db.scalar(select(func.count()).select_from(ImagePair)) == 0
        assert not [p for p in (blobs.root / "sha256").rglob("*") if p.is_file()]
        # The damaged pair is skipped, so the next capture replays the next pair.
        pair, _ = capture_pair(db, blobs, backend, QC, session.id)
        assert pair.provenance["replay"]["pair_index"] == 1


@pytest.mark.parametrize(
    "change,error",
    [
        (lambda m: m["pairs"][0].pop("synthetic"), ValidationError),
        (lambda m: m["pairs"][0].update(rgb="../outside.svg"), ValueError),
        (lambda m: m["pairs"][0].update(rgb_sha256="ABC"), ValidationError),
        (lambda m: m.update(format="other/1"), ValidationError),
        (lambda m: m.update(pairs=[]), ValidationError),
    ],
)
def test_bad_manifests_are_refused_at_load(tmp_path, change, error):
    manifest = edit_manifest(write_synthetic_manifest(tmp_path / "set"), change)
    with pytest.raises(error):
        DatasetReplayBackend(manifest)


def test_unreadable_replay_file_fails_the_capture(tmp_path):
    manifest = write_synthetic_manifest(tmp_path, count=1)
    os.remove(tmp_path / json.loads(manifest.read_text())["pairs"][0]["rgb"])
    with pytest.raises(CaptureFailed, match="unreadable"):
        with DatasetReplayBackend(manifest).capture():
            pass


class BlockingBackend(CaptureBackend):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def _capture(self):
        self.entered.set()
        assert self.release.wait(5)
        return CaptureBundle(b"r", b"n", "dataset_replay", True, datetime.now(UTC))


def test_concurrent_capture_is_serialized_and_the_second_is_busy():
    backend = BlockingBackend()
    done = []

    def first():
        with backend.capture() as bundle:
            done.append(bundle)

    thread = threading.Thread(target=first)
    thread.start()
    assert backend.entered.wait(5)
    with pytest.raises(CaptureBusy):
        with backend.capture():
            pass
    backend.release.set()
    thread.join(5)
    assert len(done) == 1
    with backend.capture() as bundle:  # the lock is free again
        assert bundle.rgb == b"r"


def test_rejected_capture_does_not_consume_a_replay_pair(tmp_path, storage):
    engine, blobs = storage
    backend = DatasetReplayBackend(write_synthetic_manifest(tmp_path / "set", count=3))
    with Db(engine) as db:
        closed = create_session(db, name="Closed", storage_label="closed", sample_id=SAMPLE)
        capture_pair(db, blobs, backend, QC, closed.id)  # replays pair 0
        sessions.submit(db, closed.id)
        with pytest.raises(sessions.SessionNotFound):
            capture_pair(db, blobs, backend, QC, uuid4())
        with pytest.raises(sessions.SessionClosed):
            capture_pair(db, blobs, backend, QC, closed.id)
        open_ = create_session(db, name="Open", storage_label="open", sample_id=SAMPLE)
        pair, _ = capture_pair(db, blobs, backend, QC, open_.id)
        assert pair.provenance["replay"]["pair_index"] == 1


def test_capture_without_a_sample_is_stored_offline(tmp_path, storage):
    # OD-16 is open: capture must not need a sample; the sync entry fails later, data kept.
    engine, blobs = storage
    backend = DatasetReplayBackend(write_synthetic_manifest(tmp_path / "set", count=2))
    with Db(engine) as db:
        unsampled = create_session(db, name="NoSample", storage_label="no-sample")
        pair, _ = capture_pair(db, blobs, backend, QC, unsampled.id)
        assert pair.sample_id is None
        pair, _ = capture_pair(db, blobs, backend, QC, sessions.TRAINING_SESSION_ID, training=True)
        assert pair.sample_id is None


def test_discard_waiting_on_a_capture_cannot_break_its_result(storage):
    engine, blobs = storage
    backend = BlockingBackend()
    with Db(engine) as db:
        session_id = create_session(db, name="Race", storage_label="race", sample_id=SAMPLE).id
    result, errors = [], []

    def run_capture():
        with Db(engine) as db:
            try:
                result.append(capture_pair(db, blobs, backend, FakeCaptureQc(), session_id))
            except Exception as exc:  # surfaced by the assert below
                errors.append(exc)

    def run_discard():
        with Db(engine) as db, backend.locked(wait=True):
            sessions.discard(db, session_id)

    capturing = threading.Thread(target=run_capture)
    capturing.start()
    assert backend.entered.wait(5)
    discarding = threading.Thread(target=run_discard)
    discarding.start()
    backend.release.set()
    capturing.join(5)
    discarding.join(5)
    assert errors == []
    pair, index = result[0]
    assert (index, pair.is_synthetic) == (1, True)
    assert pair.id and pair.captured_at
    with Db(engine) as db:
        assert db.scalar(select(func.count()).select_from(ImagePair)) == 0  # discard ran after


def test_training_capture_never_replaces_a_pair(storage):
    engine, blobs = storage
    backend = SimulatedBackend()
    with Db(engine) as db:
        first, _ = capture_pair(
            db,
            blobs,
            backend,
            QC,
            sessions.TRAINING_SESSION_ID,
            training=True,
            training_sample_id=SAMPLE,
        )
        _, index = capture_pair(
            db,
            blobs,
            backend,
            QC,
            sessions.TRAINING_SESSION_ID,
            training=True,
            training_sample_id=SAMPLE,
            replace_pair_id=first.id,
        )
        assert index == 2
        assert db.get(ImagePair, first.id) is not None


def test_grab_needs_the_lock_held_by_the_calling_thread():
    backend = SimulatedBackend()
    with pytest.raises(RuntimeError):
        backend.grab()
    errors = []

    def other_thread():
        try:
            backend.grab()
        except RuntimeError as exc:
            errors.append(exc)

    with backend.locked():
        thread = threading.Thread(target=other_thread)
        thread.start()
        thread.join(5)
        assert backend.grab().is_synthetic  # the owner may grab
    assert len(errors) == 1
