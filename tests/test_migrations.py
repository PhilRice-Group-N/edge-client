"""Upgrading an existing 0001 database to the outbox-worker schema keeps its rows."""

from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from edge.storage.blobs import BlobStore
from edge.storage.db import MIGRATIONS, make_engine
from edge.storage.models import Base
from edge.storage.repository import create_session, record_pair


def alembic(engine, action, revision):
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        getattr(command, action)(config, revision)


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / "edge.sqlite3")
    yield engine
    engine.dispose()


def outbox_status_checks(engine):
    checks = inspect(engine).get_check_constraints("sync_outbox")
    return [c["sqltext"] for c in checks if c["name"] == "ck_sync_outbox_status"]


def test_upgrade_from_0001_keeps_rows_and_allows_failed(engine, tmp_path):
    alembic(engine, "upgrade", "0001")
    with engine.begin() as connection:  # a row written by the 0001 schema
        connection.execute(
            text(
                "INSERT INTO capture_sessions (id, name, storage_label, created_at)"
                " VALUES ('s', 's', 's', '2026-12-01')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO image_pairs (id, session_id, capture_source, is_synthetic, rgb_sha256,"
                " nir_sha256, qc_status, captured_at, created_at) VALUES ('p', 's',"
                " 'dataset_replay', 1, :d, :d, 'not_run', '2026-12-01', '2026-12-01')"
            ),
            {"d": "a" * 64},
        )
        connection.execute(
            text(
                "INSERT INTO sync_outbox (id, idempotency_key, payload, payload_sha256, status,"
                " retry_count, image_pair_id, created_at)"
                " VALUES ('o', 'k', '{}', :d, 'pending', 3, 'p', '2026-12-01')"
            ),
            {"d": "b" * 64},
        )

    alembic(engine, "upgrade", "head")

    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
        row = connection.execute(
            text(
                "SELECT idempotency_key, retry_count, payload, status, last_error FROM sync_outbox"
            )
        ).one()
    # 0004: a pending pre-v1 body can never be accepted, so it fails visibly and keeps its data.
    assert tuple(row) == ("k", 3, "{}", "failed", "pre-v1 sync payload; recapture under a sample")
    assert len(outbox_status_checks(engine)) == 1
    assert "ix_sync_outbox_due" in {i["name"] for i in inspect(engine).get_indexes("sync_outbox")}
    with engine.begin() as connection:
        connection.execute(text("UPDATE sync_outbox SET status = 'failed'"))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("UPDATE sync_outbox SET status = 'lost'"))


def test_downgrade_returns_failed_rows_to_pending(engine, tmp_path):
    alembic(engine, "upgrade", "head")
    blobs = BlobStore(tmp_path / "blobs")
    with Session(engine) as db:
        session = create_session(db, name="s", storage_label="s")
        record_pair(
            db,
            blobs,
            session_id=session.id,
            rgb=b"r",
            nir=b"n",
            capture_source="dataset_replay",
            is_synthetic=True,
            held=False,
            captured_at=datetime.now(UTC),
        )
    with engine.begin() as connection:
        connection.execute(text("UPDATE sync_outbox SET status = 'failed'"))

    alembic(engine, "downgrade", "0002")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT status FROM sync_outbox")) == "pending"
    assert "last_error" not in {c["name"] for c in inspect(engine).get_columns("sync_outbox")}
