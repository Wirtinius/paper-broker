"""The balance is counted from the history. No database here: a history is just a list."""

from dataclasses import dataclass
from random import Random

from accounts.balance import count


@dataclass
class Line:
    kind: str
    data: dict


def deposited(amount, deposit="d1"):
    return Line("MoneyDeposited", {"deposit": deposit, "amount": amount})


def held(order, amount):
    return Line("MoneyHeld", {"order": order, "amount": amount})


def refused(order, amount):
    return Line("HoldRefused", {"order": order, "amount": amount, "reason": "not enough money"})


def charged(order, amount):
    return Line("MoneyCharged", {"order": order, "amount": amount})


def released(order, amount):
    return Line("MoneyReleased", {"order": order, "amount": amount})


def test_no_events_no_money():
    balance = count([])
    assert (balance.free, balance.held, balance.spent) == (0, {}, 0)


def test_deposits_add_up():
    balance = count([deposited(1000, "d1"), deposited(500, "d2")])
    assert balance.free == 1500


def test_held_money_is_not_free_and_not_spent():
    balance = count([deposited(1000), held("a", 300)])
    assert (balance.free, balance.held, balance.spent) == (700, {"a": 300}, 0)


def test_charged_money_is_spent():
    balance = count([deposited(1000), held("a", 300), charged("a", 300)])
    assert (balance.free, balance.held, balance.spent) == (700, {}, 300)


def test_released_money_is_free_again():
    balance = count([deposited(1000), held("a", 300), released("a", 300)])
    assert (balance.free, balance.held, balance.spent) == (1000, {}, 0)


def test_a_refusal_moves_no_money():
    balance = count([deposited(100), refused("a", 300)])
    assert (balance.free, balance.held, balance.spent) == (100, {}, 0)


def test_two_orders_do_not_mix():
    balance = count([deposited(1000), held("a", 300), held("b", 500), charged("a", 300)])
    assert (balance.free, balance.held, balance.spent) == (200, {"b": 500}, 300)


def test_remembers_which_deposits_and_orders_have_an_answer():
    balance = count([deposited(1000, "d1"), held("a", 300), refused("b", 5000), charged("a", 300)])
    assert balance.seen == {"d1", "a", "b"}


def test_money_never_appears_or_disappears():
    """300 random histories. After every single event: deposited = free + held + spent."""
    random = Random(7)
    for _ in range(300):
        history, deposits, open_orders = [], 0, {}
        for step in range(30):
            action = random.choice(["deposit", "hold", "charge", "release"])
            if action == "deposit":
                amount = random.randint(1, 1000)
                deposits += amount
                history.append(deposited(amount, f"d{step}"))
            elif action == "hold" and (free := count(history).free) > 0:
                open_orders[f"o{step}"] = random.randint(1, free)
                history.append(held(f"o{step}", open_orders[f"o{step}"]))
            elif action in ("charge", "release") and open_orders:
                order, amount = open_orders.popitem()
                history.append((charged if action == "charge" else released)(order, amount))
            balance = count(history)
            assert balance.free + sum(balance.held.values()) + balance.spent == deposits
            assert balance.free >= 0
