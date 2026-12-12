import hashlib
import json
import os
import threading
from datetime import UTC, datetime, timedelta, timezone

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from edge.storage.check import check, main
from edge.storage.models import CAPTURE_SOURCES, Base, CaptureSession, ImagePair, SyncOutbox
from edge.storage.repository import create_session, record_pair


def capture(db, blobs, session_id, *, rgb=b"rgb", nir=b"nir", **overrides):
    values = dict(
        capture_source="dataset_replay",
        is_synthetic=True,
        held=True,
        captured_at=datetime.now(UTC),
    )
    values.update(overrides)
    return record_pair(db, blobs, session_id=session_id, rgb=rgb, nir=nir, **values)


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_fresh_database_migrates_to_the_models(storage):
    engine, _ = storage
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0002"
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


def test_aware_datetimes_round_trip_as_the_utc_instant(storage):
    engine, blobs = storage
    plus8 = timezone(timedelta(hours=8))
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        pair = record_pair(
            db,
            blobs,
            session_id=session.id,
            rgb=b"rgb",
            nir=b"nir",
            capture_source="dataset_replay",
            is_synthetic=True,
            held=True,
            captured_at=datetime(2026, 12, 12, 10, 0, tzinfo=plus8),
        )
        pair_id = pair.id
    with Session(engine) as db:
        stored = db.get(ImagePair, pair_id)
        assert stored.captured_at == datetime(2026, 12, 12, 2, 0, tzinfo=UTC)
        assert stored.captured_at.tzinfo is UTC
        assert stored.created_at.tzinfo is UTC


def test_naive_datetimes_are_rejected(storage):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        with pytest.raises(ValueError):
            capture(db, blobs, session.id, captured_at=datetime(2026, 12, 12, 10, 0))
        assert not (blobs.root / "sha256").exists()  # rejected before any blob was written

        db.add(
            ImagePair(
                session_id=session.id,
                capture_source="dataset_replay",
                is_synthetic=True,
                rgb_sha256="a" * 64,
                nir_sha256="b" * 64,
                captured_at=datetime(2026, 12, 12, 10, 0),
            )
        )
        with pytest.raises(StatementError):
            db.commit()


def test_record_pair_succeeds_while_another_connection_commits_mid_blob_write(storage):
    engine, blobs = storage
    entered, release = threading.Event(), threading.Event()
    real_put = blobs.put

    def slow_put(data):
        entered.set()
        assert release.wait(10)
        return real_put(data)

    blobs.put = slow_put
    outcome = {}

    def writer():
        try:
            with Session(engine) as db:
                outcome["pair"] = capture(db, blobs, session_id)
        except BaseException as error:
            outcome["error"] = error

    with Session(engine) as db:
        session_id = create_session(db, name="Plot 4", storage_label="plot-4").id
    thread = threading.Thread(target=writer)
    thread.start()
    assert entered.wait(10)
    with Session(engine) as other:  # commits while record_pair is inside blobs.put
        create_session(other, name="Plot 5", storage_label="plot-5")
    release.set()
    thread.join(20)
    assert "error" not in outcome, outcome.get("error")
    assert outcome["pair"] is not None


def test_failed_commit_rolls_the_session_back(storage):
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
        assert (
            db.scalar(select(func.count()).select_from(CaptureSession)) == 1
        )  # usable, no rollback needed


def test_database_rejects_malformed_digests(storage):
    engine, _ = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        db.add(
            ImagePair(
                session_id=session.id,
                capture_source="dataset_replay",
                is_synthetic=True,
                rgb_sha256="A" * 64,
                nir_sha256="b" * 64,
                captured_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_check_is_read_only_and_does_not_create_directories(storage, tmp_path):
    engine, blobs = storage
    with Session(engine) as db:
        capture(db, blobs, create_session(db, name="Plot 4", storage_label="plot-4").id)
    engine.dispose()
    data = tmp_path / "data"
    (data / "blobs" / "tmp").rmdir()

    def listing():  # SQLite adds empty -wal/-shm sidecars when it opens a WAL database, even ro
        return sorted(
            str(p.relative_to(data))
            for p in data.rglob("*")
            if not p.name.endswith(("-wal", "-shm"))
        )

    before, modified = listing(), (data / "edge.sqlite3").stat().st_mtime_ns
    assert main([str(data)]) == 0
    assert listing() == before  # no blobs/tmp, no new directories
    assert (data / "edge.sqlite3").stat().st_mtime_ns == modified


def test_check_reports_a_malformed_digest_without_crashing(storage, tmp_path):
    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Plot 4", storage_label="plot-4")
        capture(db, blobs, session.id)
        db.execute(text("PRAGMA ignore_check_constraints=ON"))
        db.execute(text("UPDATE image_pairs SET rgb_sha256 = :bad"), {"bad": "../" + "a" * 61})
        db.commit()
        problems, _ = check(db, blobs)
    assert any("malformed digest" in problem for problem in problems)
    engine.dispose()
    assert main([str(tmp_path / "data")]) == 1


def test_delete_pair_rows_refuses_a_pair_released_for_sync(storage):
    from edge.storage.repository import delete_pair_rows

    engine, blobs = storage
    with Session(engine) as db:
        session = create_session(db, name="Training", storage_label="training")
        pair = capture(db, blobs, session.id, held=False)
        with pytest.raises(ValueError, match="queued for sync"):
            delete_pair_rows(db, pair.id)


def test_migrations_round_trip_with_rows(tmp_path):
    from alembic import command
    from alembic.config import Config

    from edge.storage.db import MIGRATIONS, make_engine

    engine = make_engine(tmp_path / "rt.sqlite3")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))

    def run(step, revision):
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    run(command.upgrade, "0001")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO capture_sessions (id, name, storage_label, created_at) "
            "VALUES ('s1', 'n', 'l', '2026-01-01 00:00:00')"
        )
        connection.exec_driver_sql(
            "INSERT INTO image_pairs (id, session_id, capture_source, is_synthetic, rgb_sha256, "
            "nir_sha256, qc_status, captured_at, created_at) VALUES ('p1', 's1', "
            f"'dataset_replay', 1, '{'a' * 64}', '{'b' * 64}', 'not_run', "
            "'2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
    run(command.upgrade, "0002")
    run(command.downgrade, "0001")
    run(command.upgrade, "0002")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM image_pairs").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    engine.dispose()
