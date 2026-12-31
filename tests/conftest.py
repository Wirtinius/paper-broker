import pytest

from visitor import Visitor


@pytest.fixture
def visitor():
    return Visitor()


@pytest.fixture
def neighbour():
    """Somebody else on the same page. Must not notice anything."""
    return Visitor()
