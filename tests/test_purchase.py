"""The normal life: money in, shares out."""

from uuid import uuid4

from visitor import OVER


def test_buy(visitor):
    visitor.deposit(100_000)
    order = visitor.buy("saiga", 3)
    assert visitor.wait_until_over(order) == ["filled"]
    assert visitor.portfolio() | {"position": 0} == {
        "position": 0,
        "free": 100_000 - 3 * 4200,
        "held": 0,
        "spent": 3 * 4200,
        "shares": {"saiga": 3},
    }
    visitor.check_the_books()


def test_not_enough_money(visitor):
    visitor.deposit(4199)
    order = visitor.buy("saiga", 1)
    assert visitor.wait_until_over(order) == ["rejected"]
    assert visitor.order(order)["reason"] == "not enough money"
    assert visitor.wallet()["free"] == 4199
    visitor.check_the_books()


def test_no_shares_left(visitor):
    """The money is held first and comes back, because there is nothing to buy."""
    visitor.deposit(500_000)
    first, second = visitor.buy("tamga", 4), visitor.buy("tamga", 2)
    steps = visitor.wait_until_over(first, second)
    assert sorted(steps) == ["filled", "rejected"]
    assert "MoneyReleased" in [event["kind"] for event in visitor.events()]
    visitor.check_the_books()


def test_a_double_click_buys_once(visitor):
    visitor.deposit(100_000)
    order = str(uuid4())
    for _ in range(3):
        visitor.buy("saiga", 3, order)
    visitor.wait_until_over(order)
    assert visitor.wallet()["spent"] == 3 * 4200
    visitor.check_the_books()


def test_ten_orders_and_money_for_six(visitor):
    visitor.deposit(6 * 4200 + 4199)
    orders = [visitor.buy("saiga", 1) for _ in range(10)]
    steps = visitor.wait_until_over(*orders)
    assert (steps.count("filled"), steps.count("rejected")) == (6, 4)
    assert set(steps) <= set(OVER)
    visitor.check_the_books()


def test_every_moment_is_the_same_in_the_portfolio_and_in_the_wallet(visitor):
    """Rewind to every event. The money is recounted from zero here and compared with both services."""
    visitor.deposit(100_000)
    first = visitor.buy("saiga", 3)
    visitor.wait_until_over(first)
    visitor.deposit(50_000)
    visitor.wait_until_over(visitor.buy("samal", 5), visitor.buy("tamga", 1), visitor.buy("samal", 500))

    free = held = spent = version = 0
    shares: dict[str, int] = {}
    events = visitor.events()
    assert len(events) > 15
    for event in events:
        kind, data = event["kind"], event["data"]
        amount = data.get("amount", 0)
        if event["source"] == "wallet":
            version += 1
            free += {"MoneyDeposited": amount, "MoneyHeld": -amount, "MoneyReleased": amount}.get(kind, 0)
            held += {"MoneyHeld": amount, "MoneyReleased": -amount, "MoneyCharged": -amount}.get(kind, 0)
            spent += {"MoneyCharged": amount}.get(kind, 0)
        if kind == "SharesIssued":
            shares[data["company"]] = shares.get(data["company"], 0) + data["shares"]

        moment = visitor.portfolio(at=event["position"])
        assert (moment["free"], moment["held"], moment["spent"], moment["shares"]) == (free, held, spent, shares)
        wallet = visitor.wallet(version)
        assert (wallet["free"], wallet["held"], wallet["spent"]) == (free, held, spent)
    visitor.check_the_books()
