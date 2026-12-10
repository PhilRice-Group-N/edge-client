from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from edge.storage.blob_store import BlobIntegrityError, BlobStore
from edge.storage.database import create_engine, create_session_factory
from edge.storage.models import Base, CaptureSession, ImagePair, SyncOutbox
from edge.storage.repositories import CaptureRepository


def test_fresh_alembic_migration_has_sqlite_pragmas_and_constraints(tmp_path):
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
    table_names = set(inspect(engine).get_table_names())
    assert {"capture_sessions", "image_pairs", "sync_outbox"} <= table_names
    assert {"ix_image_pairs_capture_session_id"} <= {
        index["name"] for index in inspect(engine).get_indexes("image_pairs")
    }
    assert {"ix_sync_outbox_status_created_at"} <= {
        index["name"] for index in inspect(engine).get_indexes("sync_outbox")
    }
    with engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO capture_sessions "
                    "(id,capture_source,started_at) VALUES ('x','bad','now')"
                )
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO sync_outbox (image_pair_id,status,attempts) "
                    "VALUES ('missing','invalid',0)"
                )
            )
    engine.dispose()


def test_blob_store_deduplicates_is_read_only_and_detects_tampering(tmp_path):
    store = BlobStore(tmp_path)
    digest = store.put(b"same media bytes")
    assert store.put(b"same media bytes") == digest
    path = store.path_for(digest)
    assert store.read(digest) == b"same media bytes"
    assert path.stat().st_mode & 0o222 == 0
    path.chmod(0o644)
    path.write_bytes(b"tampered")
    with pytest.raises(BlobIntegrityError):
        store.verify(digest)


def _session_with_capture(tmp_path):
    engine = create_engine(tmp_path / "store.sqlite")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    session = factory()
    capture = CaptureSession(
        id="session-1", capture_source="dataset_replay", started_at=datetime.now(UTC)
    )
    session.add(capture)
    session.commit()
    return engine, session


def test_pair_and_outbox_commit_atomically(tmp_path):
    engine, session = _session_with_capture(tmp_path)
    store = BlobStore(tmp_path / "media")
    pair = CaptureRepository(session, store).persist_pair(
        "session-1", b"rgb", b"nir", pair_id="pair-1"
    )
    assert session.get(ImagePair, pair.id) is not None
    assert session.query(SyncOutbox).filter_by(image_pair_id=pair.id).one().status == "pending"
    assert store.read(pair.rgb_sha256) == b"rgb"
    assert store.read(pair.nir_sha256) == b"nir"
    session.close()
    engine.dispose()


class SimulatedCrash(BaseException):
    pass


@pytest.mark.parametrize("stage", ["during_temp_write", "after_temp_fsync", "after_blob_write"])
def test_blob_crash_stages_never_commit_pair_without_both_blobs(tmp_path, stage):
    engine, session = _session_with_capture(tmp_path)

    def crash(current_stage):
        if current_stage == stage:
            raise SimulatedCrash()

    store = BlobStore(tmp_path / "media", stage_hook=crash)
    with pytest.raises(SimulatedCrash):
        CaptureRepository(session, store).persist_pair("session-1", b"rgb", b"nir")
    session.rollback()
    assert session.query(ImagePair).count() == 0
    assert session.query(SyncOutbox).count() == 0
    session.close()
    engine.dispose()


@pytest.mark.parametrize("during_commit", [False, True])
def test_db_failure_or_commit_crash_rolls_back_pair_and_outbox(tmp_path, during_commit):
    engine, session = _session_with_capture(tmp_path)
    store = BlobStore(tmp_path / "media")

    def fail_commit():
        if during_commit:
            raise SimulatedCrash()
        raise RuntimeError("injected database failure")

    expected = SimulatedCrash if during_commit else RuntimeError
    with pytest.raises(expected):
        CaptureRepository(session, store).persist_pair(
            "session-1", b"rgb", b"nir", before_commit=fail_commit
        )
    assert session.query(ImagePair).count() == 0
    assert session.query(SyncOutbox).count() == 0
    session.close()
    engine.dispose()


def test_killed_process_before_sqlite_commit_leaves_no_committed_pair(tmp_path):
    db_path = tmp_path / "killed.sqlite"
    media = tmp_path / "killed-media"
    engine = create_engine(db_path)
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    with factory.begin() as session:
        session.add(
            CaptureSession(
                id="session-1",
                capture_source="dataset_replay",
                started_at=datetime.now(UTC),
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
CaptureRepository(session, BlobStore(sys.argv[2])).persist_pair(
    'session-1', b'rgb', b'nir', before_commit=lambda: os._exit(23)
)
"""
    result = subprocess.run([sys.executable, "-c", child, str(db_path), str(media)])
    assert result.returncode == 23
    engine = create_engine(db_path)
    session = create_session_factory(engine)()
    assert session.query(ImagePair).count() == 0
    assert session.query(SyncOutbox).count() == 0
    session.close()
    engine.dispose()
    store = BlobStore(media)
    assert store.read(store.digest(b"rgb")) == b"rgb"
    assert store.read(store.digest(b"nir")) == b"nir"
