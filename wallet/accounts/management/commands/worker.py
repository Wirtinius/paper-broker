import asyncio

from django.core.management.base import BaseCommand

from accounts.worker import run


class Command(BaseCommand):
    help = "Take commands from the queue and send out the messages of the outbox"

    def handle(self, **options) -> None:
        asyncio.run(run())
