from uuid import uuid4

import pytest

from accounts import service, store

pytestmark = pytest.mark.django_db


def deposit(client, account, amount, deposit=None):
    body = {"deposit": deposit or str(uuid4()), "amount": amount}
    return client.post(f"/accounts/{account}/deposits", body, content_type="application/json")


def test_a_new_account_is_empty(client, account):
    answer = client.get(f"/accounts/{account}")
    assert answer.json() == {"version": 0, "free": 0, "held": 0, "spent": 0, "fault": None}


def test_a_repeated_request_adds_the_money_once(client, account):
    number = str(uuid4())
    assert deposit(client, account, 5000, number).status_code == 201
    assert deposit(client, account, 5000, number).status_code == 200
    assert client.get(f"/accounts/{account}").json()["free"] == 5000


def test_the_balance_at_an_earlier_moment(client, account):
    deposit(client, account, 5000)
    deposit(client, account, 700)
    assert client.get(f"/accounts/{account}?version=1").json()["free"] == 5000


def test_a_full_account(client, account, monkeypatch):
    monkeypatch.setattr(service, "FULL", 1)
    assert deposit(client, account, 5000).status_code == 201
    answer = deposit(client, account, 5000)
    assert (answer.status_code, answer.json()) == (409, {"error": "This account is full. Start with an empty one."})
    assert client.get(f"/accounts/{account}").json()["free"] == 5000


def test_a_busy_account(client, account, monkeypatch):
    """Somebody else is faster ten times in a row."""

    def taken(*args):
        raise store.Conflict

    monkeypatch.setattr(store, "append", taken)
    assert deposit(client, account, 5000).status_code == 409


@pytest.mark.parametrize("amount", [0, -5, 1.5, "many", None, 10**12])
def test_wrong_amounts_are_refused(client, account, amount):
    assert deposit(client, account, amount).status_code == 400
    assert client.get(f"/accounts/{account}").json()["version"] == 0


@pytest.mark.parametrize("body", ["", "[]", "not json", "{}"])
def test_a_body_that_is_not_a_deposit(client, account, body):
    answer = client.post(f"/accounts/{account}/deposits", body, content_type="application/json")
    assert answer.status_code == 400


def test_break_and_repair(client, account):
    other = uuid4()
    client.put(f"/accounts/{account}/fault", {"step": "now", "moment": "before"}, content_type="application/json")
    assert client.get(f"/accounts/{account}").status_code == 503
    assert deposit(client, account, 100).status_code == 503
    assert deposit(client, other, 100).status_code == 201  # everybody else goes on

    assert client.delete(f"/accounts/{account}/fault").json() == {"fault": None, "knocks": 0}
    assert client.get(f"/accounts/{account}").json()["version"] == 0
    assert deposit(client, account, 100).status_code == 201


def test_a_planned_fault_does_not_show_until_the_step_is_reached(client, account):
    client.put(f"/accounts/{account}/fault", {"step": "charge", "moment": "after"}, content_type="application/json")
    answer = client.get(f"/accounts/{account}")
    assert answer.status_code == 200
    assert answer.json()["fault"] == {"step": "charge", "moment": "after", "broken": False, "knocks": 0}
