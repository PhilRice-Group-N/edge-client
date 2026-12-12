import hashlib
import json
import os
from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from edge.storage.check import check, main
from edge.storage.models import CAPTURE_SOURCES, Base, ImagePair, SyncOutbox
from edge.storage.repository import create_session, record_pair


def capture(db, blobs, session_id, *, rgb=b"rgb", nir=b"nir", **overrides):
    values = dict(capture_source="dataset_replay", is_synthetic=True, held=True)
    values.update(overrides)
    return record_pair(
        db,
        blobs,
        session_id=session_id,
        rgb=rgb,
        nir=nir,
        captured_at=datetime.now(UTC),
        **values,
    )


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_fresh_database_migrates_to_the_models(storage):
    engine, _ = storage
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
    assert {"capture_sessions", "image_pairs", "sync_outbox"} <= set(
        inspect(engine).get_table_names()
    )


def test_wal_full_sync_and_foreign_keys_are_on(storage):
    engine, _ = storage
    with engine.connect() as connection:
        assert connection.scalar(text("PRAGMA journal_mode")) == "wal"
        assert connection.scalar(text("PRAGMA synchronous")) == 2  # FULL
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1


def test_pair_and_outbox_row_commit_together(storage):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        pair = capture(db, blobs, session.id, exposure_us=8000, illumination="white")
        outbox = db.scalars(select(SyncOutbox)).one()

        assert pair.rgb_sha256 == hashlib.sha256(b"rgb").hexdigest()
        assert blobs.path(pair.nir_sha256).read_bytes() == b"nir"
        assert outbox.image_pair_id == pair.id
        assert (outbox.status, outbox.retry_count, outbox.next_attempt_at) == ("pending", 0, None)
        assert outbox.idempotency_key == f"capture_pair_upload:{pair.id}"
        assert hashlib.sha256(outbox.payload.encode()).hexdigest() == outbox.payload_sha256
        body = json.loads(outbox.payload)
        assert body["run_id"] is None
        assert body["assets"] == [
            {"kind": "rgb_original", "sha256": pair.rgb_sha256},
            {"kind": "nir_original", "sha256": pair.nir_sha256},
        ]


def test_unheld_outbox_row_is_due_at_once(storage):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Training", storage_label="training")
        capture(db, blobs, session.id, held=False)
        assert db.scalars(select(SyncOutbox)).one().next_attempt_at is not None


def test_failed_outbox_insert_rolls_back_the_pair(storage):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        db.execute(
            text(
                "CREATE TRIGGER fail_outbox BEFORE INSERT ON sync_outbox "
                "BEGIN SELECT RAISE(ABORT, 'injected'); END"
            )
        )
        db.commit()
        with pytest.raises(IntegrityError):
            capture(db, blobs, session.id)
        db.rollback()
        assert (count(db, ImagePair), count(db, SyncOutbox)) == (0, 0)


def test_rejects_non_contract_capture_source_before_writing_blobs(storage):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        with pytest.raises(ValueError):
            capture(db, blobs, session.id, capture_source="synthetic")
    assert not (blobs.root / "sha256").exists()


def test_database_enforces_contract_capture_sources(storage):
    engine, _ = storage
    assert CAPTURE_SOURCES == ("dataset_replay", "legacy_rpi_noir", "pi5_conveyor_v2")
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        db.add(
            ImagePair(
                session_id=session.id,
                capture_source="synthetic",
                is_synthetic=True,
                rgb_sha256="a" * 64,
                nir_sha256="b" * 64,
                captured_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_check_reports_damage_and_unreferenced_blobs(storage, tmp_path):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        pair = capture(db, blobs, session.id)
        assert check(db, blobs) == ([], [])
        assert main([str(tmp_path / "data")]) == 0

        orphan = blobs.put(b"never committed")
        damaged = blobs.path(pair.rgb_sha256)
        os.chmod(damaged, 0o600)
        damaged.write_bytes(b"tampered")
        missing = blobs.path(pair.nir_sha256)
        os.chmod(missing, 0o600)
        missing.unlink()

        problems, unreferenced = check(db, blobs)
        assert unreferenced == [blobs.path(orphan)]
        assert [p.split(": ", 1)[1] for p in problems] == [
            f"blob {pair.rgb_sha256} does not match its digest",
            f"blob {pair.nir_sha256} is missing",
        ]
        assert main([str(tmp_path / "data")]) == 1
