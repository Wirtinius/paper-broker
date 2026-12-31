"""The log: events are read in order, added to the end, and never overwritten."""

from uuid import uuid4

import pytest

from accounts import store
from accounts.models import Event

pytestmark = pytest.mark.django_db


def test_load_a_new_account(account):
    assert store.load(account) == []


def test_load_from_the_oldest_to_the_newest(account):
    for version in (2, 3, 1):
        Event.objects.create(account=account, version=version, kind="MoneyDeposited", data={"amount": version})
    assert [event.version for event in store.load(account)] == [1, 2, 3]


def test_load_only_this_account(account):
    Event.objects.create(account=account, version=1, kind="MoneyDeposited", data={"amount": 100})
    Event.objects.create(account=uuid4(), version=1, kind="MoneyDeposited", data={"amount": 999})
    assert [event.data["amount"] for event in store.load(account)] == [100]


def test_append_returns_the_new_event(account):
    event = store.append(account, 0, "MoneyDeposited", {"amount": 100})
    assert event.version == 1
    assert (event.kind, event.data) == ("MoneyDeposited", {"amount": 100})
    assert event.account == account


def test_append_gives_the_next_number(account):
    store.append(account, 0, "MoneyDeposited", {"amount": 100})
    store.append(account, 1, "MoneyDeposited", {"amount": 200})
    store.append(account, 2, "MoneyDeposited", {"amount": 300})
    history = Event.objects.filter(account=account).order_by("version")
    assert [(event.version, event.data["amount"]) for event in history] == [(1, 100), (2, 200), (3, 300)]


def test_append_does_not_write_the_same_number_twice(account):
    """Two processes have both seen one event, and both want to write number 2."""
    store.append(account, 0, "MoneyDeposited", {"amount": 100})
    store.append(account, 1, "MoneyHeld", {"order": "a", "amount": 80})
    with pytest.raises(store.Conflict):
        store.append(account, 1, "MoneyHeld", {"order": "b", "amount": 80})


def test_append_leaves_the_history_whole_after_a_conflict(account):
    store.append(account, 0, "MoneyDeposited", {"amount": 100})
    with pytest.raises(store.Conflict):
        store.append(account, 0, "MoneyDeposited", {"amount": 200})
    assert [event.data["amount"] for event in Event.objects.filter(account=account)] == [100]
