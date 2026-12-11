"""SQLite engine and session configuration."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Engine, event
from sqlalchemy import create_engine as sqlalchemy_create_engine
from sqlalchemy.orm import Session, sessionmaker


def create_engine(database_url: str | Path, *, busy_timeout_ms: int = 5000) -> Engine:
    """Create a SQLite engine configured for durable WAL-backed operation."""
    url = str(database_url)
    if isinstance(database_url, Path):
        url = f"sqlite:///{database_url.as_posix()}"
    if url == ":memory:":
        url = "sqlite:///:memory:"
    elif not url.startswith("sqlite:"):
        url = f"sqlite:///{Path(url).resolve().as_posix()}"
    engine = sqlalchemy_create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def configure_sqlite(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        cursor.execute("PRAGMA synchronous=FULL")
        if cursor.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


def create_session_factory(engine: Engine) -> Callable[[], Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
