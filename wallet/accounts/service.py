"""What the wallet can do. Every action reads the history, decides, and adds one event."""

from collections.abc import Callable
from uuid import UUID

from django.db import transaction

from accounts import faults, store
from accounts.balance import Balance, count
from accounts.models import Event, Outbox

ATTEMPTS = 10
FULL = 200  # deposits and orders in one account: every request counts all of them, so there has to be an end

type Decision = tuple[str, dict] | None  # an event to write, or None if this was done before


class Busy(Exception):
    """Too many others write to this account right now."""


class Full(Exception):
    """The account takes no more deposits. Orders that are on their way still get their answers."""


def change(account: UUID, step: str, decide: Callable[[Balance], Decision]) -> Event | None:
    """Save one event and the message about it in one transaction.

    If somebody else writes to the account in between, the number of our event is taken.
    Then everything starts again, with their event in the history.
    """
    for _ in range(ATTEMPTS):
        history = store.load(account)
        decision = decide(count(history))
        if decision is None:
            return None
        try:
            with transaction.atomic():
                event = store.append(account, len(history), *decision)
                announce(event)
                faults.reach(account, step, "after")
            return event
        except store.Conflict:
            continue
    raise Busy(account)


def announce(event: Event) -> None:
    event.refresh_from_db(fields=["happened_at"])  # the database has set the time
    Outbox.objects.create(
        account=event.account,
        subject=f"events.wallet.{event.account}.{event.kind}",
        key=f"wallet:{event.account}:{event.version}",
        body={
            "source": "wallet",
            "account": str(event.account),
            "version": event.version,
            "kind": event.kind,
            "data": event.data,
            "happened_at": event.happened_at.isoformat(),
        },
    )


def deposit(account: UUID, deposit: str, amount: int) -> Event | None:
    def decide(balance: Balance) -> Decision:
        if deposit in balance.seen:
            return None
        if len(balance.seen) >= FULL:
            raise Full(account)
        return "MoneyDeposited", {"deposit": deposit, "amount": amount}

    return change(account, "deposit", decide)


def hold(account: UUID, order: str, amount: int) -> Event | None:
    """Freeze the money for an order. A refusal is written down too.

    Without that, the same command could come twice and get two different answers:
    "no" now, and "yes" a second later, when the visitor has added money.
    """

    def decide(balance: Balance) -> Decision:
        if order in balance.seen:
            return None
        if amount > balance.free:
            return "HoldRefused", {"order": order, "amount": amount, "reason": "not enough money"}
        return "MoneyHeld", {"order": order, "amount": amount}

    return change(account, "hold", decide)


def charge(account: UUID, order: str) -> Event | None:
    """Take the frozen money. A second command for the same order finds nothing to take."""

    def decide(balance: Balance) -> Decision:
        if order not in balance.held:
            return None
        return "MoneyCharged", {"order": order, "amount": balance.held[order]}

    return change(account, "charge", decide)


def release(account: UUID, order: str) -> Event | None:
    """Give the frozen money back."""

    def decide(balance: Balance) -> Decision:
        if order not in balance.held:
            return None
        return "MoneyReleased", {"order": order, "amount": balance.held[order]}

    return change(account, "release", decide)
