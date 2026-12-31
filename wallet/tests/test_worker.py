"""One command from the queue. `do` returns True when the queue may forget the message."""

import json

import pytest

from accounts import faults, service, store
from accounts.models import Outbox
from accounts.worker import do, waiting

pytestmark = pytest.mark.django_db


@pytest.fixture
def send(account):
    def send(step, **command):
        return do(f"commands.wallet.{step}", json.dumps({"account": str(account), "order": "a", **command}).encode())

    return send


def kinds(account):
    return [event.kind for event in store.load(account)]


def test_does_what_the_message_says(account, send):
    service.deposit(account, "d1", 1000)
    assert send("hold", amount=300) and send("charge")
    assert kinds(account) == ["MoneyDeposited", "MoneyHeld", "MoneyCharged"]


def test_dies_before_the_work_is_saved(account, send):
    service.deposit(account, "d1", 1000)
    faults.plan(account, "hold", "before")
    assert not send("hold", amount=300)
    assert not send("hold", amount=300)  # the queue comes again, still nobody there
    assert kinds(account) == ["MoneyDeposited"]
    assert faults.describe(account)["knocks"] == 2

    assert faults.repair(account) == 2
    assert send("hold", amount=300)
    assert kinds(account) == ["MoneyDeposited", "MoneyHeld"]


def test_dies_after_the_work_is_saved(account, send):
    """The worst moment: the money is taken, and nobody knows. The command will come again."""
    service.deposit(account, "d1", 1000)
    send("hold", amount=300)
    Outbox.objects.all().delete()
    faults.plan(account, "charge", "after")

    assert not send("charge")
    assert not send("charge")
    assert kinds(account)[-1] == "MoneyCharged"
    assert waiting() == []  # a dead service sends nothing

    faults.repair(account)
    assert send("charge")
    assert kinds(account).count("MoneyCharged") == 1
    assert [message.subject for message in waiting()] == [f"events.wallet.{account}.MoneyCharged"]


def test_a_visitor_who_leaves_does_not_break_the_service_for_ever(account, send, monkeypatch):
    service.deposit(account, "d1", 1000)
    faults.plan(account, "now", "before")
    assert not send("hold", amount=300)
    monkeypatch.setattr(faults, "REPAIRED_AFTER", faults.timedelta(0))
    assert send("hold", amount=300)
    assert faults.describe(account) is None


@pytest.mark.parametrize("body", [b"not json", b"{}", b"[]", b'{"account": "1"}'])
def test_unreadable_messages_raise(body):
    with pytest.raises((ValueError, KeyError, TypeError)):
        do("commands.wallet.hold", body)
