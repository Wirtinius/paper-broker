"""Copies the events of the wallet and of the orders from the queue into the database.

A message may overtake an earlier one that waits for its second try. So a message is only a signal here:
this account has news. The events themselves are read from the stream, one after another. The copy never
has holes, and nothing gets into the past later.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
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

NextEvent = Callable[[UUID, int], Awaitable[tuple[int, dict]]]


async def take(pool: AsyncConnectionPool, next_event: NextEvent, account: UUID, position: int) -> bool:
    """There is an event at this position. False means that the queue must keep the message and come again."""
    async with pool.connection() as conn:  # one transaction
        if await store.knock(conn, account):
            return False
        last = await store.last_position(conn, account)
        while last < position:
            last, event = await next_event(account, last)
            await store.save(conn, last, event)
        return True


def reader(js: JetStreamContext) -> NextEvent:
    async def next_event(account: UUID, after: int) -> tuple[int, dict]:
        """The first event of this account behind a position, whoever has sent it."""
        message = await js.get_msg(STREAM, seq=after + 1, subject=f"events.*.{account}.*", next=True)
        return message.seq, json.loads(message.data)

    return next_event


async def consume(pool: AsyncConnectionPool, js: JetStreamContext) -> None:
    config = ConsumerConfig(ack_wait=5, max_ack_pending=10_000)
    queue = await js.pull_subscribe("events.>", durable="portfolio", stream=STREAM, config=config)
    next_event = reader(js)
    while True:
        try:
            [message] = await queue.fetch(1, timeout=30)
        except NothingYet:
            continue
        try:
            _, _, account, _ = message.subject.split(".")  # events.wallet.<account>.MoneyHeld
            account = UUID(account)
        except ValueError:
            log.error("unknown message: %s", message.subject)
            await message.term()
            continue
        try:
            done = await take(pool, next_event, account, message.metadata.sequence.stream)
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
