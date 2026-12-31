"""A visitor who asks too often is stopped at the door, and nobody else notices it."""

import random
from collections import Counter

# Cloudflare writes the address of the visitor into this header. Without it, on your own computer, there is no limit
NAME = "CF-Connecting-IP"


def come_from(visitor, address: str) -> None:
    visitor.http.headers[NAME] = address


def some_address() -> str:
    return f"2001:db8::{random.randrange(1, 0xFFFF):x}:{random.randrange(1, 0xFFFF):x}"


def test_too_many_requests(visitor, neighbour):
    come_from(visitor, some_address())
    come_from(neighbour, some_address())
    answers = [visitor.ask("wallet") for _ in range(200)]
    codes = Counter(answer.status_code for answer in answers)
    assert set(codes) == {200, 429}
    assert codes[200] >= 60  # nobody can click so fast
    stopped = next(answer for answer in answers if answer.status_code == 429)
    assert stopped.json()["error"] == "Too many requests from your address. Wait a few seconds."
    assert neighbour.ask("wallet").status_code == 200


def test_changes_have_a_lower_limit_than_questions(visitor):
    come_from(visitor, some_address())
    codes = [visitor.ask("wallet", "/fault", "DELETE").status_code for _ in range(30)]
    assert 20 <= codes.count(200) < 30
    assert codes[-1] == 429
    assert visitor.ask("wallet").status_code == 200


def test_no_limit_without_cloudflare(visitor):
    assert {visitor.ask("orders").status_code for _ in range(200)} == {200}
