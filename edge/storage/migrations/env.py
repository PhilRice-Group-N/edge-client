"""Alembic environment: uses the caller's connection, or ``-x db=<file>`` from the CLI."""

from pathlib import Path

from alembic import context

from edge.storage.db import make_engine
from edge.storage.models import Base


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    db = context.get_x_argument(as_dictionary=True).get("db")
    if not db:
        raise SystemExit("Pass the SQLite file: alembic -x db=<path> <command>")
    with make_engine(Path(db)).connect() as connection:
        run(connection)
