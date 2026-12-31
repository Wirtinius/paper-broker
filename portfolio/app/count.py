"""The portfolio is not stored anywhere. It is counted from the events of the wallet and of the orders."""

from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass
class Portfolio:
    """All amounts are in cents."""

    free: int = 0
    held: int = 0
    spent: int = 0
    shares: dict[str, int] = field(default_factory=dict)  # company -> number of shares


def count(events: Iterable[dict]) -> Portfolio:
    portfolio = Portfolio()
    for event in events:
        data = event["data"]
        match event["kind"]:
            case "MoneyDeposited":
                portfolio.free += data["amount"]
            case "MoneyHeld":
                portfolio.free -= data["amount"]
                portfolio.held += data["amount"]
            case "MoneyCharged":
                portfolio.held -= data["amount"]
                portfolio.spent += data["amount"]
            case "MoneyReleased":
                portfolio.held -= data["amount"]
                portfolio.free += data["amount"]
            case "SharesIssued":
                portfolio.shares[data["company"]] = portfolio.shares.get(data["company"], 0) + data["shares"]
    return portfolio


def rewind(events: Iterable[dict], position: int) -> Portfolio:
    """The portfolio as it was right after the event with this position."""
    return count(event for event in events if event["position"] <= position)
