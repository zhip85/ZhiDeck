"""PostgreSQL checkpointer for runs that may pause for user confirmation."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from beework.config import settings

CHECKPOINT_SCHEMA = "langgraph"
_SETUP_LOCK_ID = 0x4257454C


@contextmanager
def postgres_checkpointer() -> Iterator[PostgresSaver]:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "postgresql":
        raise RuntimeError("LangGraph checkpointing requires PostgreSQL")

    conninfo = make_conninfo(
        url.set(drivername="postgresql").render_as_string(hide_password=False),
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
    )
    with psycopg.connect(conninfo, autocommit=True, row_factory=dict_row) as connection:
        connection.execute(f"CREATE SCHEMA IF NOT EXISTS {CHECKPOINT_SCHEMA}")
        connection.execute("SELECT pg_advisory_lock(%s)", (_SETUP_LOCK_ID,))
        try:
            checkpointer = PostgresSaver(connection)
            checkpointer.setup()
        finally:
            connection.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK_ID,))
        yield checkpointer


def delete_run_checkpoint(run_id: str) -> None:
    with postgres_checkpointer() as checkpointer:
        checkpointer.delete_thread(run_id)
