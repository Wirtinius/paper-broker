"""All SQL lives here."""

from datetime import timedelta
from pathlib import Path
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
REPAIRED_AFTER = timedelta(minutes=3)  # a visitor may leave without pressing "repair"


def make_pool(url: str) -> AsyncConnectionPool:
    # A connection is checked before it is given out, so a restart of PostgreSQL costs no failed request
    check = AsyncConnectionPool.check_connection
    return AsyncConnectionPool(url, max_size=10, open=False, check=check, kwargs={"row_factory": dict_row})


async def create_tables(conn: AsyncConnection) -> None:
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(1)")  # several copies may start at the same moment
        await conn.execute(SCHEMA)


async def save(conn: AsyncConnection, position: int, event: dict) -> bool:
    """Keep one event. False means that an earlier event of the same account has not come yet.

    So the history here never has holes, and the portfolio is never counted from half of it.
    """
    values = {**event, "position": position, "data": Jsonb(event["data"]), "before": event["version"] - 1}
    cursor = await conn.execute(
        """INSERT INTO events (position, source, account, version, kind, data, happened_at)
           SELECT %(position)s, %(source)s, %(account)s, %(version)s, %(kind)s, %(data)s, %(happened_at)s
           WHERE %(before)s = 0 OR EXISTS (
               SELECT FROM events WHERE account = %(account)s AND source = %(source)s AND version = %(before)s
           )
           ON CONFLICT DO NOTHING""",
        values,
    )
    return cursor.rowcount == 1 or await has(conn, event)


async def has(conn: AsyncConnection, event: dict) -> bool:
    cursor = await conn.execute(
        "SELECT FROM events WHERE account = %(account)s AND source = %(source)s AND version = %(version)s", event
    )
    return cursor.rowcount == 1


async def load(conn: AsyncConnection, account: UUID) -> list[dict]:
    cursor = await conn.execute(
        """SELECT position, source, version, kind, data, happened_at FROM events
           WHERE account = %s ORDER BY position""",
        (account,),
    )
    return await cursor.fetchall()


async def break_it(conn: AsyncConnection, account: UUID) -> None:
    await conn.execute(
        """INSERT INTO faults (account) VALUES (%s)
           ON CONFLICT (account) DO UPDATE SET broken_at = now(), knocks = 0""",
        (account,),
    )


async def repair(conn: AsyncConnection, account: UUID) -> int:
    """Switch the service on again. Returns how many times the queue came in vain."""
    cursor = await conn.execute("DELETE FROM faults WHERE account = %s RETURNING knocks", (account,))
    row = await cursor.fetchone()
    return row["knocks"] if row else 0


async def fault(conn: AsyncConnection, account: UUID) -> dict | None:
    cursor = await conn.execute(
        "SELECT knocks FROM faults WHERE account = %s AND broken_at > now() - %s", (account, REPAIRED_AFTER)
    )
    row = await cursor.fetchone()
    return row and {"step": "now", "moment": "before", "broken": True, "knocks": row["knocks"]}


async def knock(conn: AsyncConnection, account: UUID) -> bool:
    """A message has arrived. True if there is nobody to take it."""
    cursor = await conn.execute(
        "UPDATE faults SET knocks = knocks + 1 WHERE account = %s AND broken_at > now() - %s",
        (account, REPAIRED_AFTER),
    )
    return cursor.rowcount == 1
