"""Copies the events of the wallet and of the orders from the queue into the database."""

import asyncio
import json
import logging
from uuid import UUID

import nats
from nats.errors import TimeoutError as NothingYet
from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig
from nats.js.errors import BadRequestError, NotFoundError
from psycopg_pool import AsyncConnectionPool

from app import store

log = logging.getLogger("portfolio.consumer")

STREAM = "BROKER"
SUBJECTS = ["commands.>", "events.>"]
KNOCK_AGAIN = 0.5  # seconds until the queue comes again with a message that nobody took


async def take(pool: AsyncConnectionPool, position: int, body: bytes) -> bool:
    """Take one event. False means that the queue must keep the message and come again."""
    event = json.loads(body)
    account = UUID(event["account"])
    async with pool.connection() as conn:
        if await store.knock(conn, account):
            return False
        return await store.save(conn, position, event)


async def consume(pool: AsyncConnectionPool, js: JetStreamContext) -> None:
    config = ConsumerConfig(ack_wait=5, max_ack_pending=10_000)
    queue = await js.pull_subscribe("events.>", durable="portfolio", stream=STREAM, config=config)
    while True:
        try:
            [message] = await queue.fetch(1, timeout=30)
        except NothingYet:
            continue
        try:
            done = await take(pool, message.metadata.sequence.stream, message.data)
        except (ValueError, KeyError, TypeError):
            log.exception("unreadable message: %r", message.data[:200])
            await message.term()
            continue
        except Exception:  # the database is away, for example: nothing is saved, try again later
            log.exception("could not save %s", message.subject)
            done = False
        await (message.ack() if done else message.nak(delay=KNOCK_AGAIN))


async def open_stream(js: JetStreamContext) -> None:
    """The first service that starts creates the stream, the others find it."""
    try:
        await js.stream_info(STREAM)
    except NotFoundError:
        try:
            await js.add_stream(name=STREAM, subjects=SUBJECTS)
        except BadRequestError:  # another service was faster
            await js.stream_info(STREAM)


async def run(pool: AsyncConnectionPool, nats_url: str) -> None:
    client = await nats.connect(nats_url, name="portfolio", max_reconnect_attempts=-1, reconnect_time_wait=0.5)
    try:
        while True:
            try:
                js = client.jetstream()
                await open_stream(js)
                await consume(pool, js)
            except Exception as error:
                log.warning("stopped, starting again: %r", error)
                await asyncio.sleep(0.5)
    finally:
        await client.close()
