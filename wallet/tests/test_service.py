"""Commands: what is written, what is refused, and what happens when the same thing comes twice or at once."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import DatabaseError, connection, transaction

from accounts import service, store
from accounts.balance import count
from accounts.models import Event, Outbox

pytestmark = pytest.mark.django_db


def kinds(account):
    return [event.kind for event in store.load(account)]


def test_hold_then_charge(account):
    service.deposit(account, "d1", 1000)
    service.hold(account, "a", 300)
    service.charge(account, "a")
    assert kinds(account) == ["MoneyDeposited", "MoneyHeld", "MoneyCharged"]
    balance = count(store.load(account))
    assert (balance.free, balance.held, balance.spent) == (700, {}, 300)


def test_hold_then_release(account):
    service.deposit(account, "d1", 1000)
    service.hold(account, "a", 300)
    service.release(account, "a")
    assert count(store.load(account)).free == 1000


def test_no_more_than_there_is(account):
    service.deposit(account, "d1", 1000)
    assert service.hold(account, "a", 1001).kind == "HoldRefused"
    assert service.hold(account, "b", 1000).kind == "MoneyHeld"


def test_every_repeat_changes_nothing(account):
    for _ in range(3):
        service.deposit(account, "d1", 1000)
    for _ in range(3):
        service.hold(account, "a", 300)
    for _ in range(3):
        service.charge(account, "a")
    assert kinds(account) == ["MoneyDeposited", "MoneyHeld", "MoneyCharged"]


def test_a_refused_order_stays_refused(account):
    """The command comes twice, and money arrives in between. The answer must not change."""
    service.deposit(account, "d1", 100)
    assert service.hold(account, "a", 300).kind == "HoldRefused"
    service.deposit(account, "d2", 1000)
    assert service.hold(account, "a", 300) is None
    assert count(store.load(account)).free == 1100


def test_a_full_account_takes_no_deposit_but_answers_every_order(account, monkeypatch):
    monkeypatch.setattr(service, "FULL", 2)
    service.deposit(account, "d1", 1000)
    service.hold(account, "a", 300)
    with pytest.raises(service.Full):
        service.deposit(account, "d2", 1000)
    assert service.deposit(account, "d1", 1000) is None  # a repeat is not a new deposit
    service.hold(account, "b", 300)
    service.charge(account, "a")
    service.release(account, "b")
    assert kinds(account) == ["MoneyDeposited", "MoneyHeld", "MoneyHeld", "MoneyCharged", "MoneyReleased"]


def test_charged_money_cannot_be_released_and_the_other_way_round(account):
    service.deposit(account, "d1", 1000)
    service.hold(account, "a", 300)
    service.hold(account, "b", 200)
    service.charge(account, "a")
    service.release(account, "b")
    assert service.release(account, "a") is None
    assert service.charge(account, "b") is None
    balance = count(store.load(account))
    assert (balance.free, balance.held, balance.spent) == (700, {}, 300)


def test_an_event_and_its_message_are_saved_together(account):
    service.deposit(account, "d1", 1000)
    [message] = Outbox.objects.filter(account=account)
    assert message.subject == f"events.wallet.{account}.MoneyDeposited"
    assert (message.body["version"], message.body["data"]) == (1, {"deposit": "d1", "amount": 1000})


def test_no_message_no_event(account, monkeypatch):
    def fail(event):
        raise RuntimeError("the process dies here")

    monkeypatch.setattr(service, "announce", fail)
    with pytest.raises(RuntimeError):
        service.deposit(account, "d1", 1000)
    assert store.load(account) == []


def test_postgres_refuses_to_change_or_delete_events(account):
    service.deposit(account, "d1", 1000)
    for spoil in (lambda e: e.update(data={"amount": 9999}), lambda e: e.delete()):
        with pytest.raises(DatabaseError, match="never changed or deleted"), transaction.atomic():
            spoil(Event.objects.filter(account=account))
    assert store.load(account)[0].data["amount"] == 1000


def at_once(*calls):
    """Run all calls at the same moment, each with its own connection to the database."""

    def run(call):
        try:
            return call()
        finally:
            connection.close()

    with ThreadPoolExecutor(len(calls)) as threads:
        return [future.result() for future in [threads.submit(run, call) for call in calls]]


@pytest.mark.django_db(transaction=True)
def test_two_orders_of_800_with_1000_on_the_account(account):
    service.deposit(account, "d1", 1000)
    answers = at_once(lambda: service.hold(account, "a", 800), lambda: service.hold(account, "b", 800))
    assert sorted(event.kind for event in answers) == ["HoldRefused", "MoneyHeld"]
    assert count(store.load(account)).free == 200


@pytest.mark.django_db(transaction=True)
def test_the_same_charge_eight_times_at_once(account):
    service.deposit(account, "d1", 1000)
    service.hold(account, "a", 300)
    answers = at_once(*[lambda: service.charge(account, "a")] * 8)
    assert len([event for event in answers if event]) == 1
    assert count(store.load(account)).spent == 300
