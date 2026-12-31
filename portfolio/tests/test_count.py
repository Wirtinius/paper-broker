"""The portfolio is counted from events of two services, for now and for any moment before."""

import pytest

from app.count import count, rewind

ORDER = {"order": "a", "company": "saiga", "shares": 3, "price": 4200, "amount": 12600}

# One purchase from the first cent to the end, as it comes from the queue. Positions have gaps:
# commands stand in the same queue and take numbers too.
PURCHASE = [
    {"position": 1, "kind": "MoneyDeposited", "data": {"deposit": "d1", "amount": 100_000}},
    {"position": 2, "kind": "OrderPlaced", "data": ORDER},
    {"position": 4, "kind": "MoneyHeld", "data": {"order": "a", "amount": 12600}},
    {"position": 5, "kind": "SharesIssued", "data": ORDER},
    {"position": 7, "kind": "MoneyCharged", "data": {"order": "a", "amount": 12600}},
    {"position": 8, "kind": "OrderFilled", "data": {"order": "a"}},
]


def event(kind, **data):
    return {"position": 1, "kind": kind, "data": data}


def money(portfolio):
    return portfolio.free, portfolio.held, portfolio.spent


def test_count_nothing():
    assert money(count([])) == (0, 0, 0)
    assert count([]).shares == {}


def test_count_deposits():
    assert money(count([event("MoneyDeposited", amount=100), event("MoneyDeposited", amount=50)])) == (150, 0, 0)


def test_count_a_whole_purchase():
    portfolio = count(PURCHASE)
    assert money(portfolio) == (87_400, 0, 12_600)
    assert portfolio.shares == {"saiga": 3}


def test_count_a_purchase_that_failed():
    events = [
        event("MoneyDeposited", amount=1000),
        event("MoneyHeld", order="a", amount=600),
        event("SharesRefused", order="a", reason="no shares left"),
        event("MoneyReleased", order="a", amount=600),
        event("OrderRejected", order="a", reason="no shares left"),
    ]
    assert money(count(events)) == (1000, 0, 0)
    assert count(events).shares == {}


def test_count_shares_of_the_same_company_add_up():
    events = [
        event("SharesIssued", order="a", company="saiga", shares=3),
        event("SharesIssued", order="b", company="tamga", shares=1),
        event("SharesIssued", order="c", company="saiga", shares=2),
    ]
    assert count(events).shares == {"saiga": 5, "tamga": 1}


def test_count_skips_events_it_does_not_know():
    """The other services may add new kinds of events. The portfolio must not fall over."""
    assert money(count([event("MoneyDeposited", amount=100), event("SomethingNew", color="green")])) == (100, 0, 0)


@pytest.mark.parametrize(
    ("position", "expected", "shares"),
    [
        (0, (0, 0, 0), {}),
        (1, (100_000, 0, 0), {}),
        (3, (100_000, 0, 0), {}),  # there is no event 3, so we see the moment after event 2
        (4, (87_400, 12_600, 0), {}),
        (5, (87_400, 12_600, 0), {"saiga": 3}),
        (7, (87_400, 0, 12_600), {"saiga": 3}),
        (999, (87_400, 0, 12_600), {"saiga": 3}),
    ],
)
def test_rewind(position, expected, shares):
    portfolio = rewind(PURCHASE, position)
    assert money(portfolio) == expected
    assert portfolio.shares == shares


def test_rewind_does_not_touch_the_events():
    before = [dict(event) for event in PURCHASE]
    rewind(PURCHASE, 4)
    assert before == PURCHASE
