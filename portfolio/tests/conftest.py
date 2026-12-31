from uuid import uuid4

import httpx
import psycopg
import pytest

from app import api, store
from app.config import Settings


@pytest.fixture(scope="session")
def database_url() -> str:
    """The tests use a database of their own on the server of docker-compose.yml."""
    url = Settings().database_url
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS test_portfolio WITH (FORCE)")
        conn.execute("CREATE DATABASE test_portfolio")
    return url.rsplit("/", 1)[0] + "/test_portfolio"


@pytest.fixture
async def pool(database_url):
    async with store.make_pool(database_url) as pool:
        async with pool.connection() as conn:
            await store.create_tables(conn)
        yield pool


@pytest.fixture
async def client(pool):
    api.app.state.pool = pool
    async with httpx.AsyncClient(transport=httpx.ASGITransport(api.app), base_url="http://portfolio") as client:
        yield client


@pytest.fixture
def account():
    return str(uuid4())
