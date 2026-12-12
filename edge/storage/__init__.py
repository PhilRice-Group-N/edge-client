"""Local persistence: SQLite WAL, the SHA-256 blob store and the sync outbox (EDGE-M1-02 #5)."""

from pathlib import Path

from sqlalchemy import Engine

from edge.storage.blobs import BlobStore, makedirs_durable
from edge.storage.db import make_engine, migrate

DB_FILE = "edge.sqlite3"
BLOB_DIR = "blobs"


def open_storage(data_dir: Path) -> tuple[Engine, BlobStore]:
    """Startup path: migrate the database and drop interrupted blob writes."""
    makedirs_durable(data_dir)
    engine = make_engine(data_dir / DB_FILE)
    migrate(engine)
    blobs = BlobStore(data_dir / BLOB_DIR)
    blobs.discard_partial_writes()
    return engine, blobs
