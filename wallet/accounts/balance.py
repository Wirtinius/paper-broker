"""The balance is not stored anywhere. It is counted from the events."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from accounts.models import Event


@dataclass
class Balance:
    """All amounts are in cents."""

    free: int = 0
    held: dict[str, int] = field(default_factory=dict)  # order -> money frozen for it
    spent: int = 0
    seen: set[str] = field(default_factory=set)  # deposits and orders that already have an answer


def count(history: Iterable[Event]) -> Balance:
    balance = Balance()
    for event in history:
        data = event.data
        match event.kind:
            case "MoneyDeposited":
                balance.free += data["amount"]
                balance.seen.add(data["deposit"])
            case "MoneyHeld":
                balance.free -= data["amount"]
                balance.held[data["order"]] = data["amount"]
                balance.seen.add(data["order"])
            case "HoldRefused":
                balance.seen.add(data["order"])
            case "MoneyCharged":
                balance.spent += balance.held.pop(data["order"])
            case "MoneyReleased":
                balance.free += balance.held.pop(data["order"])
    return balance
