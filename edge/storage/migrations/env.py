"""Alembic environment: uses the caller's connection, or ``-x db=<file>`` from the CLI."""

from pathlib import Path

from alembic import context

from edge.storage.db import make_engine
from edge.storage.models import Base


def run(connection) -> None:
    # Batch migrations rebuild tables (DROP + rename); with foreign keys on, dropping a referenced
    # table fails. The pragma is a no-op inside a transaction, so set it on the raw connection
    # (autocommit) before Alembic begins, then verify nothing was left dangling.
    raw = connection.connection.dbapi_connection
    raw.execute("PRAGMA foreign_keys=OFF")
    try:
        context.configure(
            connection=connection, target_metadata=Base.metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()
    finally:
        raw.execute("PRAGMA foreign_keys=ON")
    violations = raw.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise RuntimeError(f"migration left foreign key violations: {violations}")


connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    db = context.get_x_argument(as_dictionary=True).get("db")
    if not db:
        raise SystemExit("Pass the SQLite file: alembic -x db=<path> <command>")
    with make_engine(Path(db)).connect() as connection:
        run(connection)
