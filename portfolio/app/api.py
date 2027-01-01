import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection
from pydantic import BaseModel

from app import consumer, store
from app.config import Settings
from app.count import count, rewind

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    async with store.make_pool(settings.database_url) as pool:
        async with pool.connection() as conn:
            await store.create_tables(conn)
        app.state.pool = pool
        listening = asyncio.create_task(consumer.run(pool, settings.nats_url))
        yield
        listening.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await listening


app = FastAPI(title="Portfolio", lifespan=lifespan)


async def connection(request: Request):
    async with request.app.state.pool.connection() as conn:
        yield conn


# "function": the transaction ends before the answer goes out. By default FastAPI answers first and saves after it
Connection = Annotated[AsyncConnection, Depends(connection, scope="function")]


class Down(Exception):
    def __init__(self, fault: dict):
        self.fault = fault


@app.exception_handler(Down)
async def down(request: Request, error: Down) -> JSONResponse:
    return JSONResponse({"error": "The portfolio is down", "fault": error.fault}, status_code=503)


async def working(account: UUID, conn: Connection) -> UUID:
    """The account of the request, unless the service is broken for it."""
    if fault := await store.fault(conn, account):
        raise Down(fault)
    return account


Account = Annotated[UUID, Depends(working)]


class Portfolio(BaseModel):
    """All amounts are in cents. The position is the last event that is counted."""

    position: int
    free: int
    held: int
    spent: int
    shares: dict[str, int]


class Event(BaseModel):
    position: int
    source: str
    version: int
    kind: str
    data: dict
    happened_at: datetime


@app.get("/accounts/{account}", response_model=Portfolio)
async def portfolio(account: Account, conn: Connection, at: int | None = None):
    """The portfolio now, or as it was right after the event with position `at`."""
    events = await store.load(conn, account)
    if at is not None and at < 0:
        raise HTTPException(422, "A position is not negative")
    counted = count(events) if at is None else rewind(events, at)
    seen = [event["position"] for event in events if at is None or event["position"] <= at]
    return {"position": seen[-1] if seen else 0, **asdict(counted)}


@app.get("/accounts/{account}/events", response_model=list[Event])
async def events(account: Account, conn: Connection):
    return await store.load(conn, account)


@app.put("/accounts/{account}/fault")
async def break_it(account: UUID, conn: Connection):
    await store.break_it(conn, account)
    return {"fault": await store.fault(conn, account)}


@app.delete("/accounts/{account}/fault")
async def repair(account: UUID, conn: Connection):
    return {"fault": None, "knocks": await store.repair(conn, account)}


@app.get("/health")
async def health(conn: Connection):
    await conn.execute("SELECT 1")
    return {"status": "ok"}
