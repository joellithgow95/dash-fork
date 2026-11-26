import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from dash.db import Store, migrate
from dash.queue import CHAT, UPDATE
from dash.sources.db import SourceStore

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")
FEED = "atom:https://f/releases.atom"
PAGE = "web:https://s/"

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DASH_TEST_DATABASE_URL to a throwaway Postgres with pgvector"
)


@pytest.fixture
async def store() -> AsyncIterator[Store]:
    await asyncio.to_thread(migrate, DATABASE_URL)
    async with Store.connect(DATABASE_URL) as connected:
        async with connected.sessions() as session, session.begin():
            await session.execute(text("TRUNCATE timeline"))
        yield connected


async def test_last_item_at_is_the_newest_update_from_each_source(store: Store) -> None:
    await store.add_timeline("a", UPDATE, {"source": FEED})
    await store.add_timeline("b", UPDATE, {"source": FEED})
    await store.add_timeline("c", CHAT, {"source": PAGE})
    await store.add_timeline("d", UPDATE, {"source": "web:https://other/"})

    seen = await SourceStore(store.sessions).last_item_at([FEED, PAGE])

    assert list(seen) == [FEED]
    assert seen[FEED].tzinfo is not None
    assert seen[FEED] <= datetime.now(UTC)


async def test_last_item_at_with_no_sources_is_empty(store: Store) -> None:
    assert await SourceStore(store.sessions).last_item_at([]) == {}
