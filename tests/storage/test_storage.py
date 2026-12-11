from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from edge.storage.blob_store import BlobIntegrityError, BlobStore
from edge.storage.database import create_engine, create_session_factory
from edge.storage.digests import canonical_sync_envelope, sync_payload_sha256
from edge.storage.models import Base, CaptureSession, ImagePair, SyncOutbox
from edge.storage.repositories import CaptureRepository, OutboxRepository


def test_fresh_alembic_migration_has_sqlite_pragmas_schema_and_constraints(tmp_path):
    db_path = tmp_path / "fresh.sqlite"
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        check=True,
        env={**os.environ, "GV_EDGE_DATABASE_URL": f"sqlite:///{db_path.as_posix()}"},
    )
    engine = create_engine(db_path)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar() == 2
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
    assert {"capture_sessions", "image_pairs", "sync_outbox"} <= set(
        inspect(engine).get_table_names()
    )
    assert {"ix_image_pairs_session_id"} <= {
        index["name"] for index in inspect(engine).get_indexes("image_pairs")
    }
    assert {"ix_sync_outbox_status_next_attempt"} <= {
        index["name"] for index in inspect(engine).get_indexes("sync_outbox")
    }
    columns = {
        table: {column["name"] for column in inspect(engine).get_columns(table)}
        for table in ("capture_sessions", "image_pairs", "sync_outbox")
    }
    assert {"capture_source", "device_id", "sample_id", "cultivar_id"} <= columns[
        "capture_sessions"
    ]
    assert {
        "session_id",
        "exposure",
        "gain",
        "illumination_state",
        "qc_status",
        "qc_flags_json",
    } <= columns["image_pairs"]
    assert {
        "idempotency_key",
        "payload_sha256",
        "payload_json",
        "retry_count",
        "next_attempt_at",
    } <= columns["sync_outbox"]

    with engine.begin() as connection:
        sources = ("dataset_replay", "legacy_rpi_noir", "pi5_conveyor_v2")
        for source in sources:
            connection.execute(
                text(
                    "INSERT INTO capture_sessions (id,capture_source,started_at) "
                    "VALUES (:id,:source,'2026-01-01')"
                ),
                {"id": source, "source": source},
            )
        statuses = ("pending", "acknowledged", "quarantined_conflict")
        for index, status in enumerate(statuses):
            pair_id = f"pair-{index}"
            connection.execute(
                text(
                    "INSERT INTO image_pairs "
                    "(id,session_id,rgb_sha256,nir_sha256,exposure,gain,illumination_state,"
                    "captured_at,qc_status,qc_flags_json) VALUES "
                    "(:id,:session_id,:rgb,:nir,1200,8,'nir_on','2026-01-01','passed','[]')"
                ),
                {
                    "id": pair_id,
                    "session_id": sources[index],
                    "rgb": "a" * 64,
                    "nir": "b" * 64,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO sync_outbox "
                    "(id,idempotency_key,payload_sha256,payload_json,image_pair_id,"
                    "status,retry_count) "
                    "VALUES (:id,:key,:digest,'{}',:pair,:status,0)"
                ),
                {
                    "id": f"outbox-{index}",
                    "key": f"idempotency-{index}",
                    "digest": "c" * 64,
                    "pair": pair_id,
                    "status": status,
                },
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO capture_sessions "
                    "(id,capture_source,started_at) VALUES ('bad','invalid','2026-01-01')"
                )
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO sync_outbox "
                    "(id,idempotency_key,payload_sha256,payload_json,image_pair_id,"
                    "status,retry_count) "
                    "VALUES ('bad-outbox','bad-key',:digest,'{}','pair-0','invalid',0)"
                ),
                {"digest": "d" * 64},
            )
    engine.dispose()


def test_sync_digest_matches_wg3_v1_vectors():
    vectors = [
        (
            {
                "event_type": "capture_pair_upload",
                "payload": {},
                "assets": [],
                "image_pair_id": None,
                "run_id": None,
            },
            "b776a48237766820d543bb0b493ef275691b5a81270f62fe58ffb3c5906f1e4f",
        ),
        (
            {
                "event_type": "capture_pair_upload",
                "payload": {},
                "assets": [
                    {"role": "rgb", "sha256": "a" * 64},
                    {"role": "nir", "sha256": "b" * 64},
                ],
                "image_pair_id": None,
                "run_id": None,
            },
            "b28bb65554e3587d6d674293de048321082f7be5f0909fd2304be58550f05205",
        ),
        (
            {
                "event_type": "capture_pair_upload",
                "payload": {
                    "measurements": {"integer": 1, "count": 10, "small_integer": 7},
                    "cultivar": "NSIC Rc 222 — Malagkit (Pula)",
                },
                "assets": [],
                "image_pair_id": "6f1c2a9e-0000-4000-8000-000000000004",
                "run_id": "6f1c2a9e-0000-4000-8000-000000000006",
            },
            "debca13c89dda58f13a4d435e0d1e0eeaaaa6b50baa01722be2e3415527a3482",
        ),
        (
            {
                "event_type": "capture_pair_upload",
                "payload": {"nested": {"z": 2, "a": 1}},
                "assets": [
                    {"role": "rgb", "sha256": "a" * 64},
                    {"role": "nir", "sha256": "b" * 64},
                ],
                "image_pair_id": "6f1c2a9e-0000-4000-8000-000000000004",
                "run_id": "6f1c2a9e-0000-4000-8000-000000000006",
            },
            "5ef9094d2860a32dffb3f5c5e17fb597f566789704cb20efd5f6a22cc90cdd23",
        ),
    ]
    for envelope, expected in vectors:
        canonical = canonical_sync_envelope(envelope)
        assert sync_payload_sha256(envelope) == expected
        assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == expected
    with pytest.raises(ValueError, match="non-integer"):
        canonical_sync_envelope(
            {
                "event_type": "e",
                "payload": {"value": 1.5},
                "assets": [],
                "image_pair_id": None,
                "run_id": None,
            }
        )


def test_blob_store_deduplicates_without_replacing_and_detects_tampering(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "nested" / "media")
    digest = store.put(b"same media bytes")
    path = store.path_for(digest)
    assert path.read_bytes() == b"same media bytes"
    assert path.stat().st_mode & 0o222 == 0

    def fail_replace(*_args):
        raise AssertionError("valid existing blob must not be replaced")

    monkeypatch.setattr(os, "replace", fail_replace)
    assert store.put(b"same media bytes") == digest
    monkeypatch.undo()

    path.chmod(0o644)
    path.write_bytes(b"tampered")
    with pytest.raises(BlobIntegrityError):
        store.verify(digest)
    with pytest.raises(BlobIntegrityError):
        store.put(b"same media bytes")
    assert path.read_bytes() == b"tampered"
    assert len(list((store.root / ".locks").glob("*.lock"))) <= 256


def test_blob_write_fails_if_readonly_mode_cannot_be_set(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "media")
    original_chmod = Path.chmod

    def fail_readonly(path, mode, *args, **kwargs):
        if mode == 0o444:
            raise PermissionError("injected chmod failure")
        return original_chmod(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "chmod", fail_readonly)
    digest = store.digest(b"protected")
    with pytest.raises(PermissionError, match="injected"):
        store.put(b"protected")
    assert not store.path_for(digest).exists()


def test_blob_directory_entries_are_fsynced_through_all_new_shards(tmp_path, monkeypatch):
    calls: list[Path] = []
    monkeypatch.setattr(BlobStore, "_fsync_directory", staticmethod(calls.append))
    root = tmp_path / "new-root" / "nested-store"
    store = BlobStore(root)
    digest = store.digest(b"blob")
    store._ensure_directories(store.path_for(digest).parent)
    assert root.parent in calls
    assert root in calls
    assert root / digest[:2] in calls


def _session_with_capture(tmp_path):
    engine = create_engine(tmp_path / "store.sqlite")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    session = factory()
    capture = CaptureSession(
        id="session-1",
        capture_source="dataset_replay",
        started_at=datetime.now(UTC),
        device_id="device-1",
        sample_id="sample-1",
        cultivar_id="cultivar-1",
    )
    session.add(capture)
    session.commit()
    return engine, session


def _persist(repository, session_id="session-1", **kwargs):
    defaults = {
        "exposure": 1200,
        "gain": 8,
        "illumination_state": "nir_on",
        "qc_status": "passed",
        "qc_flags": [],
    }
    defaults.update(kwargs)
    return repository.persist_pair(
        session_id,
        b"rgb",
        b"nir",
        **defaults,
    )


def test_create_session_then_pair_commits_in_one_transaction(tmp_path):
    engine = create_engine(tmp_path / "same-session.sqlite")
    Base.metadata.create_all(engine)
    session = create_session_factory(engine)()
    repository = CaptureRepository(session, BlobStore(tmp_path / "media"))
    capture = repository.create_session("dataset_replay", session_id="session-2")
    pair = _persist(repository, capture.id, pair_id="pair-2")
    assert session.get(CaptureSession, "session-2") is not None
    assert session.get(ImagePair, pair.id) is not None
    assert session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one()
    session.close()
    engine.dispose()


def test_pair_and_outbox_commit_atomically_with_stable_retry_identity(tmp_path):
    engine, session = _session_with_capture(tmp_path)
    store = BlobStore(tmp_path / "media")
    pair = _persist(CaptureRepository(session, store), pair_id="pair-1")
    outbox = session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one()
    original_key = outbox.idempotency_key
    original_digest = outbox.payload_sha256
    assert len(original_key) == 36
    assert sync_payload_sha256(json.loads(outbox.payload_json)) == original_digest
    assert store.read(pair.rgb_sha256) == b"rgb"
    assert store.read(pair.nir_sha256) == b"nir"

    repository = OutboxRepository(session)
    next_attempt = datetime.now(UTC) + timedelta(minutes=5)
    repository.defer_retry(outbox, next_attempt, error="offline")
    outbox_id = outbox.id
    session.expire_all()
    reloaded = session.get(SyncOutbox, outbox_id)
    assert reloaded is not None
    assert reloaded.retry_count == 1
    assert reloaded.next_attempt_at.replace(tzinfo=UTC) == next_attempt
    assert reloaded.idempotency_key == original_key
    assert reloaded.payload_sha256 == original_digest
    assert repository.pending(now=datetime.now(UTC)) == []
    assert len(repository.pending(now=next_attempt + timedelta(seconds=1))) == 1
    session.close()
    engine.dispose()

    engine = create_engine(tmp_path / "store.sqlite")
    session = create_session_factory(engine)()
    restarted = session.get(SyncOutbox, outbox_id)
    assert restarted is not None
    assert restarted.retry_count == 1
    assert restarted.idempotency_key == original_key
    assert restarted.payload_sha256 == original_digest
    session.close()
    engine.dispose()


def test_concurrent_stale_retry_updates_increment_database_counter(tmp_path):
    engine, session = _session_with_capture(tmp_path)
    pair = _persist(CaptureRepository(session, BlobStore(tmp_path / "media")))
    outbox_id = session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one().id
    session.commit()
    second_session = create_session_factory(engine)()
    first_entry = session.get(SyncOutbox, outbox_id)
    second_entry = second_session.get(SyncOutbox, outbox_id)
    assert first_entry is not None and second_entry is not None

    now = datetime.now(UTC)
    OutboxRepository(session).defer_retry(first_entry, now + timedelta(minutes=1), error="one")
    OutboxRepository(second_session).defer_retry(
        second_entry, now + timedelta(minutes=2), error="two"
    )

    session.expire_all()
    reloaded = session.get(SyncOutbox, outbox_id)
    assert reloaded is not None
    assert reloaded.retry_count == 2
    assert reloaded.next_attempt_at.replace(tzinfo=UTC) == now + timedelta(minutes=2)
    assert reloaded.last_error == "two"
    second_session.close()
    session.close()
    engine.dispose()


@pytest.mark.parametrize(
    ("first_transition", "second_transition"),
    [
        ("quarantine", "acknowledge"),
        ("acknowledge", "quarantine"),
    ],
)
def test_outbox_transitions_reject_stale_pending_state(
    tmp_path, first_transition, second_transition
):
    engine, first_session = _session_with_capture(tmp_path)
    pair = _persist(CaptureRepository(first_session, BlobStore(tmp_path / "media")))
    outbox_id = first_session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one().id
    first_session.commit()
    second_session = create_session_factory(engine)()
    first_entry = first_session.get(SyncOutbox, outbox_id)
    second_entry = second_session.get(SyncOutbox, outbox_id)
    assert first_entry is not None and second_entry is not None
    repositories = (OutboxRepository(first_session), OutboxRepository(second_session))
    entries = (first_entry, second_entry)

    def transition(repository, entry, name):
        if name == "quarantine":
            repository.quarantine_conflict(entry, reason="digest mismatch")
        else:
            repository.mark_acknowledged_after_verified_commit(entry)

    transition(repositories[0], entries[0], first_transition)
    with pytest.raises(ValueError, match="only pending"):
        transition(repositories[1], entries[1], second_transition)

    first_session.expire_all()
    final_entry = first_session.get(SyncOutbox, outbox_id)
    assert final_entry is not None
    assert final_entry.status == (
        "quarantined_conflict" if first_transition == "quarantine" else "acknowledged"
    )
    second_session.close()
    first_session.close()
    engine.dispose()


def test_repository_normalizes_aware_datetimes_and_rejects_naive(tmp_path):
    engine, session = _session_with_capture(tmp_path)
    repository = CaptureRepository(session, BlobStore(tmp_path / "media"))
    local_time = datetime.fromisoformat("2026-01-01T12:00:00+08:00")
    pair = _persist(repository, captured_at=local_time)
    outbox = session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one()
    session.expire(pair, ["captured_at"])
    assert pair.captured_at == datetime(2026, 1, 1, 4, tzinfo=UTC)
    assert json.loads(outbox.payload_json)["payload"]["captured_at"] == (
        "2026-01-01T04:00:00+00:00"
    )
    with pytest.raises(ValueError, match="started_at must include a timezone"):
        repository.create_session("dataset_replay", started_at=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="now must include a timezone"):
        OutboxRepository(session).pending(now=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="next_attempt_at must include a timezone"):
        OutboxRepository(session).defer_retry(outbox, datetime(2026, 1, 1))
    session.close()
    engine.dispose()


@pytest.mark.parametrize("field", ["exposure", "gain"])
def test_capture_rejects_boolean_exposure_and_gain_before_blob_write(tmp_path, field):
    engine, session = _session_with_capture(tmp_path)
    calls = []
    store = BlobStore(tmp_path / "media", stage_hook=lambda stage: calls.append(stage))
    kwargs = {field: True}
    with pytest.raises(ValueError, match="nonnegative integers"):
        _persist(CaptureRepository(session, store), **kwargs)
    assert calls == []
    assert not list((tmp_path / "media").rglob(".blob-*"))
    session.close()
    engine.dispose()


def test_invalid_float_metadata_fails_before_blob_write(tmp_path):
    engine, session = _session_with_capture(tmp_path)
    calls = []
    store = BlobStore(tmp_path / "media", stage_hook=lambda stage: calls.append(stage))
    with pytest.raises(ValueError, match="non-integer numeric"):
        _persist(CaptureRepository(session, store), metadata={"temperature": 23.5})
    assert calls == []
    assert not list((tmp_path / "media").rglob(".blob-*"))
    session.close()
    engine.dispose()


class SimulatedCrash(BaseException):
    pass


@pytest.mark.parametrize(
    "stage",
    [
        "during_temp_write",
        "after_temp_fsync",
        "after_readonly_fsync",
        "after_replace",
        "after_directory_fsync",
    ],
)
def test_injected_blob_crashes_leave_no_committed_rows(tmp_path, stage):
    engine, session = _session_with_capture(tmp_path)

    def crash(current_stage):
        if current_stage == stage:
            raise SimulatedCrash()

    store = BlobStore(tmp_path / "media", stage_hook=crash)
    with pytest.raises(SimulatedCrash):
        _persist(CaptureRepository(session, store))
    session.rollback()
    assert session.query(ImagePair).count() == 0
    assert session.query(SyncOutbox).count() == 0
    session.close()
    engine.dispose()


@pytest.mark.parametrize(
    ("kill_stage", "return_code"),
    [
        ("during_temp_write", 31),
        ("after_temp_fsync", 32),
        ("after_readonly_fsync", 33),
        ("after_replace", 34),
        ("after_directory_fsync", 35),
        ("before_commit", 36),
        ("during_commit", 37),
    ],
)
def test_process_kill_at_each_write_stage_leaves_no_committed_pair(
    tmp_path, kill_stage, return_code
):
    db_path = tmp_path / f"{kill_stage}.sqlite"
    media = tmp_path / f"{kill_stage}-media"
    engine = create_engine(db_path)
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    with factory.begin() as session:
        session.add(
            CaptureSession(
                id="session-1", capture_source="dataset_replay", started_at=datetime.now(UTC)
            )
        )
    engine.dispose()
    child = """
import os, sys
from sqlalchemy import event
from edge.storage.blob_store import BlobStore
from edge.storage.database import create_engine, create_session_factory
from edge.storage.repositories import CaptureRepository
stage, db_path, media = sys.argv[1:]
engine = create_engine(db_path)
if stage == 'during_commit':
    @event.listens_for(engine, 'connect')
    def kill_on_commit(connection, _record):
        connection.set_trace_callback(
            lambda sql: os._exit(37) if sql.strip().upper() == 'COMMIT' else None
        )
def kill(current):
    codes = {'during_temp_write':31, 'after_temp_fsync':32,
      'after_readonly_fsync':33, 'after_replace':34, 'after_directory_fsync':35}
    if current == stage:
        os._exit(codes[stage])
session = create_session_factory(engine)()
repo = CaptureRepository(session, BlobStore(media, stage_hook=kill))
kwargs = dict(exposure=1200, gain=8, illumination_state='nir_on', qc_status='passed', qc_flags=[])
if stage == 'before_commit':
    repo.persist_pair('session-1', b'rgb', b'nir', before_commit=lambda: os._exit(36), **kwargs)
else:
    repo.persist_pair('session-1', b'rgb', b'nir', **kwargs)
"""
    result = subprocess.run([sys.executable, "-c", child, kill_stage, str(db_path), str(media)])
    assert result.returncode == return_code
    engine = create_engine(db_path)
    session = create_session_factory(engine)()
    assert session.query(ImagePair).count() == 0
    assert session.query(SyncOutbox).count() == 0
    session.close()
    engine.dispose()


def test_process_kill_after_commit_reopens_with_pair_and_both_blobs(tmp_path):
    db_path = tmp_path / "committed.sqlite"
    media = tmp_path / "committed-media"
    engine = create_engine(db_path)
    Base.metadata.create_all(engine)
    with create_session_factory(engine).begin() as session:
        session.add(
            CaptureSession(
                id="session-1", capture_source="dataset_replay", started_at=datetime.now(UTC)
            )
        )
    engine.dispose()
    child = """
import os, sys
from edge.storage.blob_store import BlobStore
from edge.storage.database import create_engine, create_session_factory
from edge.storage.repositories import CaptureRepository
engine = create_engine(sys.argv[1])
session = create_session_factory(engine)()
repo = CaptureRepository(session, BlobStore(sys.argv[2]))
kwargs = dict(exposure=1200, gain=8, illumination_state='nir_on', qc_status='passed', qc_flags=[])
repo.persist_pair('session-1', b'rgb', b'nir', after_commit=lambda: os._exit(41), **kwargs)
"""
    result = subprocess.run([sys.executable, "-c", child, str(db_path), str(media)])
    assert result.returncode == 41
    engine = create_engine(db_path)
    session = create_session_factory(engine)()
    pair = session.query(ImagePair).one()
    outbox = session.query(SyncOutbox).one()
    assert outbox.image_pair_id == pair.id
    session.close()
    engine.dispose()
    store = BlobStore(media)
    assert store.read(pair.rgb_sha256) == b"rgb"
    assert store.read(pair.nir_sha256) == b"nir"


def test_concurrent_writers_deduplicate_identical_content(tmp_path):
    store = BlobStore(tmp_path / "media")
    data = b"concurrent image payload"
    with ThreadPoolExecutor(max_workers=8) as pool:
        digests = list(pool.map(store.put, [data] * 32))
    assert len(set(digests)) == 1
    path = store.path_for(digests[0])
    assert path.read_bytes() == data
    assert path.stat().st_mode & 0o222 == 0


def test_concurrent_processes_deduplicate_identical_content(tmp_path):
    root = tmp_path / "multi-process-media"
    gate = tmp_path / "start-writers"
    child = """
import sys, time
from edge.storage.blob_store import BlobStore
while not __import__('pathlib').Path(sys.argv[2]).exists():
    time.sleep(0.005)
print(BlobStore(sys.argv[1]).put(b'same across processes'))
"""
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", child, str(root), str(gate)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    gate.touch()
    results = [process.communicate(timeout=20) for process in processes]
    assert all(process.returncode == 0 for process in processes), results
    digests = {stdout.strip() for stdout, _stderr in results}
    assert digests == {BlobStore.digest(b"same across processes")}
    store = BlobStore(root)
    path = store.path_for(digests.pop())
    assert store.read(path.name) == b"same across processes"
    assert path.stat().st_mode & 0o222 == 0
