"""Messages come from the queue in any order and more than once. The portfolio must not notice."""

from itertools import count as numbers
from uuid import UUID, uuid4

import httpx
import pytest

from app import api, store
from app.consumer import take

ORDER = {"order": "a", "company": "saiga", "shares": 3, "price": 4200, "amount": 12600}
PURCHASE = [
    ("wallet", 1, "MoneyDeposited", {"deposit": "d1", "amount": 100_000}),
    ("orders", 1, "OrderPlaced", ORDER),
    ("wallet", 2, "MoneyHeld", {"order": "a", "amount": 12600}),
    ("orders", 2, "SharesIssued", ORDER),
    ("wallet", 3, "MoneyCharged", {"order": "a", "amount": 12600}),
    ("orders", 3, "OrderFilled", {"order": "a"}),
]


class Stream:
    """The queue of these tests: keeps every event at its position."""

    def __init__(self):
        self.events = {}
        self.positions = numbers(1)

    def publish(self, account, events=PURCHASE) -> list[int]:
        """Returns the positions of the events."""
        positions = []
        for source, version, kind, data in events:
            event = {"source": source, "account": account, "version": version, "kind": kind, "data": data}
            positions.append(next(self.positions))
            self.events[positions[-1]] = {**event, "happened_at": "2026-12-31T10:00:00+00:00"}
        return positions

    async def next_event(self, account: UUID, after: int) -> tuple[int, dict]:
        mine = [p for p, event in self.events.items() if p > after and event["account"] == str(account)]
        return min(mine), self.events[min(mine)]


@pytest.fixture
def stream():
    return Stream()


@pytest.fixture
def bring(pool, stream, account):
    """Brings messages, as the queue does. Returns whether they were taken."""

    async def bring(*positions, account=account):
        return [await take(pool, stream.next_event, UUID(account), position) for position in positions]

    return bring


async def test_counts_a_purchase(client, stream, bring, account):
    positions = stream.publish(account)
    await bring(*positions)
    portfolio = (await client.get(f"/accounts/{account}")).json()
    assert portfolio == {
        "position": positions[-1],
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


async def test_rewinds_to_every_moment(client, stream, bring, account):
    positions = stream.publish(account)
    await bring(*positions)
    seen = []
    for position in positions:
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


async def history(client, account) -> list[int]:
    return [event["position"] for event in (await client.get(f"/accounts/{account}/events")).json()]


async def test_a_message_that_overtakes_the_others_brings_them_along(client, stream, bring, account):
    """The earlier ones were refused and wait for their second try. Nothing may get into the past later."""
    positions = stream.publish(account)
    await bring(positions[2])
    assert await history(client, account) == positions[:3]
    await bring(positions[0], positions[5], positions[4], positions[1])
    assert await history(client, account) == positions
    assert (await client.get(f"/accounts/{account}")).json()["free"] == 87_400


async def test_the_same_event_with_a_new_position_is_kept_once(client, stream, bring, account):
    """The wallet died between sending a message and deleting it, so it has sent the message again."""
    await bring(*stream.publish(account))
    await bring(*stream.publish(account, PURCHASE[:1]))
    assert (await client.get(f"/accounts/{account}")).json()["free"] == 87_400
    await bring(*stream.publish(account, [("wallet", 4, "MoneyDeposited", {"deposit": "d2", "amount": 100})]))
    assert (await client.get(f"/accounts/{account}")).json()["free"] == 87_500


async def test_break_and_repair(client, stream, bring, account):
    positions = stream.publish(account)
    other = str(uuid4())
    [others] = stream.publish(other, PURCHASE[:1])
    await client.put(f"/accounts/{account}/fault")
    assert await bring(*positions[:2]) == [False, False]
    assert await bring(others, account=other) == [True]
    answer = await client.get(f"/accounts/{account}")
    assert (answer.status_code, answer.json()["fault"]["knocks"]) == (503, 2)
    assert await history(client, other) == [others]

    repaired = await client.delete(f"/accounts/{account}/fault")
    assert repaired.json() == {"fault": None, "knocks": 2}
    assert await bring(*positions) == [True] * 6
    assert (await client.get(f"/accounts/{account}")).json()["shares"] == {"saiga": 3}


async def test_saves_before_it_answers(client, pool, account):
    """Whoever reads the answer may ask again at once. By then the change must be in the database."""
    faults = []

    async def watched(scope, receive, send):
        async def look_first(message):
            async with pool.connection() as conn:
                faults.append(await store.fault(conn, UUID(account)))
            await send(message)

        await api.app(scope, receive, look_first)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(watched), base_url="http://portfolio") as visitor:
        await visitor.put(f"/accounts/{account}/fault")
        assert all(faults)
        faults.clear()
        await visitor.delete(f"/accounts/{account}/fault")
        assert not any(faults)


async def test_a_visitor_who_leaves_does_not_break_the_service_for_ever(client, account, monkeypatch):
    await client.put(f"/accounts/{account}/fault")
    monkeypatch.setattr(store, "REPAIRED_AFTER", store.timedelta(0))
    assert (await client.get(f"/accounts/{account}")).status_code == 200


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
