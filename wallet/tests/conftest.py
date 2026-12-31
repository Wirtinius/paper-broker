from uuid import uuid4

import pytest


@pytest.fixture
def account():
    return uuid4()
