import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from dash.db import Store, migrate

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DASH_TEST_DATABASE_URL to a throwaway Postgres with pgvector"
)


@pytest.fixture
async def store() -> AsyncIterator[Store]:
    await asyncio.to_thread(migrate, DATABASE_URL)
    async with Store.connect(DATABASE_URL) as connected:
        async with connected.sessions() as session, session.begin():
            await session.execute(text("TRUNCATE conversations CASCADE"))
        yield connected


async def test_existing_conversations_returns_only_the_ids_that_exist(store: Store) -> None:
    kept = await store.create_conversation()
    gone = await store.create_conversation()
    await store.delete_conversation(gone.id)
    unknown = uuid.uuid4()

    found = await store.existing_conversations([kept.id, gone.id, unknown])

    assert found == {kept.id}
    assert await store.existing_conversations([]) == set()
