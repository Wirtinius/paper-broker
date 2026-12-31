"""Kill real containers with SIGKILL while people are buying, then start them again.

These tests stop the system for everybody, so they run alone: uv run pytest -m kill
"""

import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from visitor import Visitor

pytestmark = pytest.mark.kill

PROJECT = Path(__file__).parents[1]
VISITORS, ORDERS = 10, 6


def compose(*command: str) -> None:
    subprocess.run(["docker", "compose", *command], cwd=PROJECT, check=True, capture_output=True)


def insist(action, *arguments) -> None:
    """Send the same request until it is answered, as a careful client does."""
    end = time.monotonic() + 40
    while True:
        try:
            return action(*arguments)
        except (AssertionError, httpx.HTTPError):
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def shop(visitor: Visitor) -> list[str]:
    """Buy one by one. The order numbers are made first, so a repeated request stays the same order."""
    orders = [str(uuid4()) for _ in range(ORDERS)]
    for number, order in enumerate(orders):
        insist(visitor.buy, "tamga" if number % 3 == 0 else "saiga", 2, order)
        time.sleep(0.2)
    return orders


@pytest.mark.parametrize("victim", ["wallet-worker", "orders", "portfolio", "nats", "postgres"])
def test_kill(victim):
    visitors = [Visitor() for _ in range(VISITORS)]
    for visitor in visitors:
        visitor.deposit(1_000_000)
    with ThreadPoolExecutor(VISITORS) as threads:
        shopping = [threads.submit(shop, visitor) for visitor in visitors]
        time.sleep(0.5)
        compose("kill", "--signal", "SIGKILL", victim)
        time.sleep(1)
        compose("start", victim)
        for visitor, orders in zip(visitors, shopping, strict=True):
            insist(visitor.wait_until_over, *orders.result())
            visitor.check_the_books()
