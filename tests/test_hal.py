import hashlib
import json
import os
import threading
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from edge.capture import capture_pair
from edge.hal import CaptureBackend, CaptureBundle, CaptureBusy, CaptureFailed
from edge.hal.replay import DatasetReplayBackend, write_synthetic_manifest
from edge.hal.simulated import SimulatedBackend
from edge.storage.models import ImagePair
from edge.storage.repository import create_session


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
        session = create_session(db, name="Replay", storage_label="replay")
        pair = capture_pair(db, blobs, DatasetReplayBackend(manifest), session.id)
        assert (pair.rgb_sha256, pair.nir_sha256) == (entry["rgb_sha256"], entry["nir_sha256"])
        assert (pair.capture_source, pair.is_synthetic) == ("dataset_replay", True)
        assert pair.provenance["original"] == entry["provenance"]


def test_digest_mismatch_is_rejected_and_nothing_is_stored(tmp_path, storage):
    engine, blobs = storage
    manifest = write_synthetic_manifest(tmp_path / "set", count=2)
    nir = tmp_path / "set" / json.loads(manifest.read_text())["pairs"][0]["nir"]
    nir.write_bytes(nir.read_bytes() + b" tampered")
    backend = DatasetReplayBackend(manifest)
    with Db(engine) as db:
        session = create_session(db, name="Replay", storage_label="replay")
        with pytest.raises(CaptureFailed, match="digest mismatch"):
            capture_pair(db, blobs, backend, session.id)
        assert db.scalar(select(func.count()).select_from(ImagePair)) == 0
        assert not [p for p in (blobs.root / "sha256").rglob("*") if p.is_file()]
        # The damaged pair is skipped, so the next capture replays the next pair.
        assert capture_pair(db, blobs, backend, session.id).provenance["replay"]["pair_index"] == 1


@pytest.mark.parametrize(
    "change,error",
    [
        (lambda m: m["pairs"][0].update(synthetic=False), ValueError),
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
