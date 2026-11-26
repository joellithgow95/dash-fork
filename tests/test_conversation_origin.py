import asyncio
import os
from collections.abc import AsyncIterator
from typing import cast

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from dash.db import Store, migrate
from dash.nango import Nango
from dash.origin import Origin
from dash.queue import Queue
from dash.web import create_app
from tests.fakes import FakeEmbedder, FakeStore

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")

IDLE_THREAD = {
    "job_id": None,
    "resolved_at": None,
    "resolved_by": None,
    "resolved_note": None,
    "state": "idle",
    "status": "open",
    "tasks": {"done": 0, "total": 0},
}

needs_database = pytest.mark.skipif(
    not DATABASE_URL, reason="set DASH_TEST_DATABASE_URL to a throwaway Postgres with pgvector"
)


@pytest.fixture
def fake() -> FakeStore:
    return FakeStore()


@pytest.fixture
def client(fake: FakeStore) -> TestClient:
    app = create_app(
        store=cast("Store", fake),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
    )
    return TestClient(app)


@pytest.fixture
async def store() -> AsyncIterator[Store]:
    await asyncio.to_thread(migrate, DATABASE_URL)
    async with Store.connect(DATABASE_URL) as connected:
        async with connected.sessions() as session, session.begin():
            await session.execute(text("TRUNCATE conversations CASCADE"))
        yield connected


async def seed(store: FakeStore | Store) -> None:
    await store.create_conversation("Plan the trip")
    await store.create_conversation("Dream 2026-11-08 03:00", origin=Origin.DREAM)
    await store.create_conversation("review a/b#1 @ abc1234", origin=Origin.REVIEW)
    await store.create_conversation("100% done", origin=Origin.ROUTINE)


def test_origin_values_are_the_five_kinds() -> None:
    assert [o.value for o in Origin] == ["chat", "dream", "review", "routine", "workflow"]


def test_create_returns_a_chat_origin(client: TestClient) -> None:
    created = client.post("/api/conversations")

    assert created.status_code == 201
    assert created.json() == {
        "id": created.json()["id"],
        "title": "New conversation",
        "mode": "fast_forward",
        "model": None,
        "origin": "chat",
        **IDLE_THREAD,
    }


def test_list_and_get_items_keep_their_fields_and_gain_origin(
    client: TestClient, fake: FakeStore
) -> None:
    created = asyncio.run(fake.create_conversation("Dream x", origin=Origin.DREAM))

    [item] = client.get("/api/conversations").json()

    assert item == {
        "id": str(created.id),
        "mode": "fast_forward",
        "model": None,
        "origin": "dream",
        "workflow_id": None,
        "routine_id": None,
        "title": "Dream x",
        "updated_at": created.updated_at.isoformat(),
        **IDLE_THREAD,
    }
    assert client.get(f"/api/conversations/{created.id}").json() == item


def test_list_filters_by_one_or_more_origins(client: TestClient, fake: FakeStore) -> None:
    asyncio.run(seed(fake))

    def titles(query: str) -> list[str]:
        return [c["title"] for c in client.get(f"/api/conversations{query}").json()]

    assert len(titles("")) == 4
    assert titles("?origin=chat") == ["Plan the trip"]
    assert titles("?origin=dream&origin=review") == [
        "Dream 2026-11-08 03:00",
        "review a/b#1 @ abc1234",
    ]


def test_a_bad_origin_is_422(client: TestClient) -> None:
    assert client.get("/api/conversations?origin=system").status_code == 422
    assert client.get("/api/conversations?origin=chat&origin=nope").status_code == 422


def test_limit_defaults_to_50_and_is_capped_at_200(client: TestClient) -> None:
    assert client.get("/api/conversations?limit=1").status_code == 200
    assert client.get("/api/conversations?limit=200").status_code == 200
    assert client.get("/api/conversations?limit=201").status_code == 422
    assert client.get("/api/conversations?limit=0").status_code == 422


def test_limit_trims_the_list(client: TestClient, fake: FakeStore) -> None:
    asyncio.run(seed(fake))

    assert len(client.get("/api/conversations?limit=2").json()) == 2


def test_q_matches_titles_without_case(client: TestClient, fake: FakeStore) -> None:
    asyncio.run(seed(fake))

    found = client.get("/api/conversations", params={"q": "PLAN"}).json()

    assert [c["title"] for c in found] == ["Plan the trip"]


@needs_database
async def test_the_store_filters_by_origin_and_escapes_wildcards(store: Store) -> None:
    await seed(store)

    assert [c.title for c in await store.conversations(origins=[Origin.DREAM])] == [
        "Dream 2026-11-08 03:00"
    ]
    assert [c.title for c in await store.conversations(query="PLAN")] == ["Plan the trip"]
    assert [c.title for c in await store.conversations(query="100%")] == ["100% done"]
    assert [c.title for c in await store.conversations(query="%")] == ["100% done"]
    assert await store.conversations(query="_") == []
    assert len(await store.conversations(limit=2)) == 2
    assert (await store.create_conversation("x")).origin == Origin.CHAT
