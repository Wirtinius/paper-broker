"""Break the purchase at every step, on both sides of the moment when the work is saved."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from visitor import Visitor, wait

STEPS = [
    ("wallet", "hold", "placed"),
    ("orders", "issue", "placed"),
    ("wallet", "charge", "issued"),
    ("orders", "finish", "issued"),
    ("wallet", "release", "refused"),
]


def broken(visitor, service):
    """The service is down and the queue has come at least twice with a message that nobody takes."""

    def look():
        answer = visitor.ask(service)
        return answer.status_code == 503 and answer.json()["fault"]["knocks"] >= 2 and answer.json()["fault"]

    return wait(look, f"{service} is broken")


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize(("service", "step", "stands"), STEPS)
def test_break_at_every_step(visitor, neighbour, service, step, stands, moment):
    shares = 9 if step == "release" else 2  # only five are on sale, so nine take the way back
    visitor.deposit(1_000_000)
    visitor.break_it(service, step, moment)
    order = visitor.buy("tamga", shares)

    broken(visitor, service)
    if service == "wallet":
        assert visitor.order(order)["step"] == stands  # we see where it hangs

    neighbour.deposit(100_000)
    assert neighbour.wait_until_over(neighbour.buy("saiga", 1)) == ["filled"]
    neighbour.check_the_books()

    visitor.repair(service)
    assert visitor.wait_until_over(order) == ["rejected" if step == "release" else "filled"]
    visitor.check_the_books()


def test_the_portfolio_catches_up(visitor):
    visitor.deposit(100_000)
    visitor.break_it("portfolio", "now", "before")
    order = visitor.buy("saiga", 3)
    broken(visitor, "portfolio")
    wait(lambda: visitor.order(order)["step"] == "filled", "the purchase does not need the portfolio")
    visitor.repair("portfolio")
    visitor.wait_until_over(order)
    visitor.check_the_books()


def histories(number: int) -> list[list[int]]:
    """Break the portfolio, buy, repair it, and write down every history that it shows while it is catching up."""
    visitor = Visitor()
    visitor.deposit(1_000_000)
    visitor.break_it("portfolio", "now", "before")
    orders = [visitor.buy("saiga", 1) for _ in range(5)]
    wait(lambda: all(visitor.order(order)["step"] == "filled" for order in orders), "all are filled")
    time.sleep(number * 0.04)  # the queue comes twice a second: somebody repairs in the middle of its round
    visitor.repair("portfolio")

    seen, everything = [], 1 + 5 * len(orders)
    while not seen or len(seen[-1]) < everything:
        seen.append([event["position"] for event in visitor.events()])
    return seen


def test_the_past_never_changes():
    """Whatever the portfolio shows on the way is the beginning of the full history. Nothing gets in between later."""
    with ThreadPoolExecutor(12) as threads:
        for seen in threads.map(histories, range(12)):
            for history in seen:
                assert history == seen[-1][: len(history)]


def test_break_everything_at_once(visitor):
    visitor.deposit(1_000_000)
    visitor.break_it("wallet", "charge", "after")
    visitor.break_it("orders", "finish", "after")
    visitor.break_it("portfolio", "now", "before")
    orders = [visitor.buy("saiga", 1), visitor.buy("samal", 1), visitor.buy("tamga", 1)]
    broken(visitor, "wallet")
    visitor.repair("wallet")
    broken(visitor, "orders")
    visitor.repair("orders")
    visitor.repair("portfolio")
    assert visitor.wait_until_over(*orders) == ["filled"] * 3
    visitor.check_the_books()
