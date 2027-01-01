"""A visitor who asks too often is stopped at the door, and nobody else notices it."""

import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

# Cloudflare writes the address of the visitor into this header. Without it, on your own computer, there is no limit
NAME = "CF-Connecting-IP"


def come_from(visitor, address: str) -> None:
    visitor.http.headers[NAME] = address


def some_address() -> str:
    return f"2001:db8::{random.randrange(1, 0xFFFF):x}:{random.randrange(1, 0xFFFF):x}"


def many(visitor, times: int, *question: str) -> list:
    """Fifty at a time. One after another is too slow for the limit when the server is far away."""
    with ThreadPoolExecutor(50) as pool:  # as many as the visitor keeps open
        return list(pool.map(lambda _: visitor.ask(*question), range(times)))


def test_too_many_requests(visitor, neighbour):
    come_from(visitor, some_address())
    come_from(neighbour, some_address())
    answers = many(visitor, 200, "wallet")
    codes = Counter(answer.status_code for answer in answers)
    assert set(codes) == {200, 429}
    assert codes[200] >= 60  # nobody can click so fast
    stopped = next(answer for answer in answers if answer.status_code == 429)
    assert stopped.json()["error"] == "Too many requests from your address. Wait a few seconds."
    assert neighbour.ask("wallet").status_code == 200


def test_changes_have_a_lower_limit_than_questions(visitor):
    come_from(visitor, some_address())
    codes = Counter(answer.status_code for answer in many(visitor, 30, "wallet", "/fault", "DELETE"))
    assert set(codes) == {200, 429}
    assert 20 <= codes[200] < 30
    assert visitor.ask("wallet").status_code == 200


def test_no_limit_without_cloudflare(visitor):
    assert {answer.status_code for answer in many(visitor, 200, "orders")} == {200}
