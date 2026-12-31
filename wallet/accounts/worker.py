"""The part of the wallet that talks to the queue.

consume: takes a command of the orders service, does it, and only then lets the queue forget it.
relay:   sends out the messages that wait in the outbox.
"""

import asyncio
import json
import logging
import signal
from uuid import UUID

import nats
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import close_old_connections
from nats.errors import TimeoutError as NothingYet
from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig
from nats.js.errors import BadRequestError, NotFoundError

from accounts import faults, service
from accounts.models import Outbox

log = logging.getLogger("wallet.worker")

STREAM = "BROKER"
SUBJECTS = ["commands.>", "events.>"]
KNOCK_AGAIN = 1  # seconds until the queue comes again with a message that nobody took
PAUSE = 0.05  # seconds between two looks into an empty outbox

COMMANDS = {"hold": service.hold, "charge": service.charge, "release": service.release}


async def in_db(function, *args):
    """Run ordinary Django code from async code, with a connection that is alive."""

    def run():
        close_old_connections()
        return function(*args)

    return await sync_to_async(run)()


def do(subject: str, body: bytes) -> bool:
    """Do one command. False means that the queue must keep the message and come again."""
    step, command = subject.rsplit(".", 1)[-1], json.loads(body)
    account = UUID(command.pop("account"))
    if faults.knock(account) or faults.reach(account, step, "before"):
        return False
    event = COMMANDS[step](account, **command)
    log.info("%s %s: %s", step, command["order"], event.kind if event else "done before, nothing to do")
    fault = faults.describe(account)
    return not (fault and fault["broken"])


async def consume(js: JetStreamContext) -> None:
    config = ConsumerConfig(ack_wait=5, max_ack_pending=10_000)
    queue = await js.pull_subscribe("commands.wallet.*", durable="wallet", stream=STREAM, config=config)
    while True:
        try:
            [message] = await queue.fetch(1, timeout=30)
        except NothingYet:
            continue
        try:
            done = await in_db(do, message.subject, message.data)
        except (ValueError, KeyError, TypeError):
            log.exception("unreadable message: %r", message.data[:200])
            await message.term()
            continue
        except Exception:  # the database is away, for example: nothing is saved, try again later
            log.exception("could not do %s", message.subject)
            done = False
        await (message.ack() if done else message.nak(delay=KNOCK_AGAIN))


def waiting() -> list[Outbox]:
    broken = faults.broken().values("account")
    return list(Outbox.objects.exclude(account__in=broken).order_by("id")[:100])


def forget(messages: list[Outbox]) -> None:
    Outbox.objects.filter(id__in=[m.id for m in messages]).delete()


async def relay(js: JetStreamContext) -> None:
    """Publish, wait until the queue has stored the message, then delete the row. In that order.

    A crash in between sends the message again. Everybody who listens can take a repeat, a loss they cannot.
    """
    while True:
        messages = await in_db(waiting)
        for message in messages:
            await js.publish(message.subject, json.dumps(message.body).encode(), headers={"Nats-Msg-Id": message.key})
        await in_db(forget, messages)
        if not messages:
            await asyncio.sleep(PAUSE)


async def open_stream(js: JetStreamContext) -> None:
    """The first service that starts creates the stream, the others find it."""
    try:
        await js.stream_info(STREAM)
    except NotFoundError:
        try:
            await js.add_stream(name=STREAM, subjects=SUBJECTS)
        except BadRequestError:  # another service was faster
            await js.stream_info(STREAM)


async def forever(work, js: JetStreamContext) -> None:
    while True:
        try:
            await open_stream(js)
            await work(js)
        except Exception as error:
            log.warning("%s stopped, starting again: %r", work.__name__, error)
            await asyncio.sleep(0.5)


async def run() -> None:
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    client = await nats.connect(settings.NATS_URL, name="wallet", max_reconnect_attempts=-1, reconnect_time_wait=0.5)
    js = client.jetstream()
    loops = [asyncio.create_task(forever(work, js)) for work in (consume, relay)]
    await stop.wait()
    for loop in loops:
        loop.cancel()
    await asyncio.gather(*loops, return_exceptions=True)
    await client.close()
