"""Events come from the queue in any order and more than once. The portfolio must not notice."""

import json
from itertools import count as numbers
from uuid import uuid4

import pytest

from app import store
from app.consumer import take

positions = numbers(1)

ORDER = {"order": "a", "company": "saiga", "shares": 3, "price": 4200, "amount": 12600}
PURCHASE = [
    ("wallet", 1, "MoneyDeposited", {"deposit": "d1", "amount": 100_000}),
    ("orders", 1, "OrderPlaced", ORDER),
    ("wallet", 2, "MoneyHeld", {"order": "a", "amount": 12600}),
    ("orders", 2, "SharesIssued", ORDER),
    ("wallet", 3, "MoneyCharged", {"order": "a", "amount": 12600}),
    ("orders", 3, "OrderFilled", {"order": "a"}),
]


def messages(account, events=PURCHASE):
    """What lies in the queue: pairs of a position and a body."""
    return [
        (
            next(positions),
            json.dumps(
                {
                    "source": source,
                    "account": account,
                    "version": version,
                    "kind": kind,
                    "data": data,
                    "happened_at": "2026-12-31T10:00:00+00:00",
                }
            ).encode(),
        )
        for source, version, kind, data in events
    ]


async def deliver(pool, queue):
    """Bring every message, and bring it again until it is taken, as the queue does."""
    for _ in range(100):
        queue = [message for message in queue if not await take(pool, *message)]
        if not queue:
            return
    raise AssertionError(f"nobody takes {queue}")


async def test_counts_a_purchase(client, pool, account):
    queue = messages(account)
    await deliver(pool, queue)
    portfolio = (await client.get(f"/accounts/{account}")).json()
    assert portfolio == {
        "position": queue[-1][0],
        "free": 87_400,
        "held": 0,
        "spent": 12_600,
        "shares": {"saiga": 3},
    }


async def test_a_new_account(client, account):
    assert (await client.get(f"/accounts/{account}")).json() == {
        "position": 0,
        "free": 0,
        "held": 0,
        "spent": 0,
        "shares": {},
    }
    assert (await client.get(f"/accounts/{account}/events")).json() == []


async def test_rewinds_to_every_moment(client, pool, account):
    queue = messages(account)
    await deliver(pool, queue)
    seen = []
    for position, _ in queue:
        portfolio = (await client.get(f"/accounts/{account}", params={"at": position})).json()
        assert portfolio["position"] == position
        seen.append((portfolio["free"], portfolio["held"], portfolio["spent"], portfolio["shares"].get("saiga", 0)))
    assert seen == [
        (100_000, 0, 0, 0),
        (100_000, 0, 0, 0),
        (87_400, 12_600, 0, 0),
        (87_400, 12_600, 0, 3),
        (87_400, 0, 12_600, 3),
        (87_400, 0, 12_600, 3),
    ]
    assert (await client.get(f"/accounts/{account}", params={"at": -1})).status_code == 422


async def test_order_and_repeats_do_not_matter(client, pool, account):
    queue = messages(account)
    await deliver(pool, list(reversed(queue)) + queue)
    events = (await client.get(f"/accounts/{account}/events")).json()
    assert [event["position"] for event in events] == [position for position, _ in queue]
    assert (await client.get(f"/accounts/{account}")).json()["free"] == 87_400


async def test_the_same_event_with_a_new_position_is_kept_once(client, pool, account):
    """The wallet died between sending a message and deleting it, so it has sent the message again."""
    queue = messages(account)
    await deliver(pool, queue)
    [(_, body)] = messages(account, PURCHASE[:1])
    assert await take(pool, 10**9, body)
    assert (await client.get(f"/accounts/{account}")).json()["free"] == 87_400


async def test_an_event_waits_for_the_one_before_it(client, pool, account):
    first, _, third, *_ = messages(account)
    assert not await take(pool, *third)
    assert (await client.get(f"/accounts/{account}/events")).json() == []
    assert await take(pool, *first)
    assert await take(pool, *third)


async def test_break_and_repair(client, pool, account):
    queue = messages(account)
    other = str(uuid4())
    await client.put(f"/accounts/{account}/fault")
    assert not await take(pool, *queue[0])
    assert not await take(pool, *queue[0])
    answer = await client.get(f"/accounts/{account}")
    assert (answer.status_code, answer.json()["fault"]["knocks"]) == (503, 2)
    assert (await client.get(f"/accounts/{other}")).status_code == 200

    repaired = await client.delete(f"/accounts/{account}/fault")
    assert repaired.json() == {"fault": None, "knocks": 2}
    await deliver(pool, queue)
    assert (await client.get(f"/accounts/{account}")).json()["shares"] == {"saiga": 3}


async def test_a_visitor_who_leaves_does_not_break_the_service_for_ever(client, account, monkeypatch):
    await client.put(f"/accounts/{account}/fault")
    monkeypatch.setattr(store, "REPAIRED_AFTER", store.timedelta(0))
    assert (await client.get(f"/accounts/{account}")).status_code == 200


@pytest.mark.parametrize("body", [b"not json", b"{}", b"[]", b'{"account": "1"}'])
async def test_unreadable_messages_raise(pool, body):
    with pytest.raises((ValueError, KeyError, TypeError)):
        await take(pool, 1, body)


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
