"""Breaks this service for one account, on purpose.

A broken service answers 503, takes no messages and sends none, as if its process had died.
There are two moments to die at: before the work of a step is saved, and after it is saved
but before the queue hears about it. The second one is where money gets charged twice in
systems that forget to check.
"""

from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import F, QuerySet
from django.utils import timezone

from accounts.models import Fault

REPAIRED_AFTER = timedelta(minutes=3)  # a visitor may leave without pressing "repair"


def broken() -> QuerySet[Fault]:
    return Fault.objects.filter(broken_at__gt=timezone.now() - REPAIRED_AFTER)


def plan(account: UUID, step: str, moment: str) -> None:
    broken_at = timezone.now() if step == "now" else None
    values = {"step": step, "moment": moment, "broken_at": broken_at, "knocks": 0}
    Fault.objects.update_or_create(account=account, defaults=values)


def repair(account: UUID) -> int:
    """Switches the service on again. Returns how many times the queue came in vain."""
    with transaction.atomic():
        fault = Fault.objects.select_for_update().filter(account=account).first()
        Fault.objects.filter(account=account).delete()
    return fault.knocks if fault else 0


def reach(account: UUID, step: str, moment: str) -> bool:
    """The work has come to this point. Breaks the service here if the visitor asked for it."""
    planned = Fault.objects.filter(account=account, step=step, moment=moment, broken_at=None)
    return planned.update(broken_at=timezone.now(), knocks=1) > 0


def knock(account: UUID) -> bool:
    """A message has arrived. True if there is nobody to take it."""
    return broken().filter(account=account).update(knocks=F("knocks") + 1) > 0


def describe(account: UUID) -> dict | None:
    """The fault of this account: a planned one, or one that is here already."""
    fault = Fault.objects.filter(account=account).first()
    if fault is None or (fault.broken_at and fault.broken_at <= timezone.now() - REPAIRED_AFTER):
        return None
    is_broken = fault.broken_at is not None
    return {"step": fault.step, "moment": fault.moment, "broken": is_broken, "knocks": fault.knocks}
