"""The log of events: read it, add one line to the end."""

from uuid import UUID

from django.db import IntegrityError, transaction

from accounts.models import Event


class Conflict(Exception):
    """Somebody else has already written an event with this number."""


def load(account: UUID) -> list[Event]:
    """All events of one account, the oldest first."""
    return list(Event.objects.filter(account=account).order_by("version"))


def append(account: UUID, after: int, kind: str, data: dict) -> Event:
    """Write the next event. `after` is the number of the last event that the caller has seen.

    If the caller has seen 6 events, the new one gets number 7. If number 7 is taken, the caller
    decided from an old history, so nothing is written and Conflict is raised.
    """
    try:
        with transaction.atomic():
            return Event.objects.create(account=account, version=after + 1, kind=kind, data=data)
    except IntegrityError as error:
        raise Conflict(f"event {after + 1} of account {account} already exists") from error
