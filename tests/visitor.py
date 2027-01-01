"""A visitor of the page: adds play money, buys shares, breaks services and repairs them."""

import os
import time
from collections.abc import Callable
from uuid import uuid4

import httpx

URL = os.environ.get("BROKER_URL", "http://localhost:5195")
OVER = ("filled", "rejected")


def wait(condition: Callable, what: str, timeout: float = 30):
    """Ask again and again until the answer is not empty, and return it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if answer := condition():
            return answer
        time.sleep(0.05)
    raise AssertionError(f"waited {timeout} s: {what}")


class Visitor:
    def __init__(self) -> None:
        self.account = str(uuid4())
        self.http = httpx.Client(base_url=URL, timeout=10, limits=httpx.Limits(max_keepalive_connections=50))
        self.deposited = 0

    def ask(self, service: str, path: str = "", method: str = "GET", **body) -> httpx.Response:
        address = f"/api/{service}/accounts/{self.account}{path}"
        return self.http.request(method, address, json=body or None)

    def deposit(self, amount: int) -> None:
        answer = self.ask("wallet", "/deposits", "POST", deposit=str(uuid4()), amount=amount)
        assert answer.status_code == 201, answer.text
        self.deposited += amount

    def buy(self, company: str, shares: int, order: str | None = None) -> str:
        order = order or str(uuid4())
        answer = self.ask("orders", "/orders", "POST", order=order, company=company, shares=shares)
        assert answer.status_code in (200, 201), answer.text
        return order

    def read(self, service: str, path: str = ""):
        """The answer of the service, or None if there is none: it is broken, killed or starting."""
        answer = self.ask(service, path)
        return answer.json() if answer.status_code == 200 else None

    def order(self, order: str) -> dict:
        orders = (self.read("orders") or {}).get("orders", [])
        return next((o for o in orders if o["order"] == order), {})

    def wallet(self, version: int | None = None) -> dict:
        return self.read("wallet", "" if version is None else f"?version={version}")

    def portfolio(self, at: int | None = None) -> dict:
        return self.read("portfolio", "" if at is None else f"?at={at}")

    def events(self) -> list[dict]:
        return self.read("portfolio", "/events")

    def break_it(self, service: str, step: str, moment: str) -> None:
        assert self.ask(service, "/fault", "PUT", step=step, moment=moment).status_code == 200

    def repair(self, service: str) -> None:
        assert self.ask(service, "/fault", "DELETE").status_code == 200

    def wait_until_over(self, *orders: str, timeout: float = 30) -> list[str]:
        """Wait until the purchases are over and the portfolio has heard about it."""

        def over():
            orders_now, wallet, events = self.read("orders"), self.read("wallet"), self.read("portfolio", "/events")
            if not (orders_now and wallet and events):
                return None
            steps = {o["order"]: o["step"] for o in orders_now["orders"]}
            everything_told = len(events) == orders_now["version"] + wallet["version"]
            return everything_told and all(steps.get(o) in OVER for o in orders) and [steps[o] for o in orders]

        return wait(over, f"orders {orders} are over", timeout)

    def check_the_books(self) -> None:
        """Nothing is lost, nothing is charged twice, and all three services agree."""
        wallet, portfolio, orders = self.wallet(), self.portfolio(), self.read("orders")["orders"]
        filled = [order for order in orders if order["step"] == "filled"]

        assert wallet["free"] + wallet["held"] + wallet["spent"] == self.deposited
        assert wallet["held"] == 0
        assert wallet["spent"] == sum(order["amount"] for order in filled)
        for amount in ("free", "held", "spent"):
            assert portfolio[amount] == wallet[amount]

        shares: dict[str, int] = {}
        for order in filled:
            shares[order["company"]] = shares.get(order["company"], 0) + order["shares"]
        assert portfolio["shares"] == shares

        events = self.events()
        for order in filled:
            mine = [event["kind"] for event in events if event["data"].get("order") == order["order"]]
            assert sorted(mine) == ["MoneyCharged", "MoneyHeld", "OrderFilled", "OrderPlaced", "SharesIssued"]
