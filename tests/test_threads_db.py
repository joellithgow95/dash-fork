import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import text, update

from dash.db import Conversation, Store, alembic_config, migrate
from dash.inbox import APPROVAL
from dash.inbox.db import InboxStore
from dash.threads import Facts, ResolvedBy, Status, TaskStatus
from dash.threads.db import TaskLimitError, TaskStore

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")
NOW = datetime(2026, 11, 11, 12, tzinfo=UTC)

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DASH_TEST_DATABASE_URL to a throwaway Postgres with pgvector"
)


@pytest.fixture
async def store() -> AsyncIterator[Store]:
    await asyncio.to_thread(migrate, DATABASE_URL)
    async with Store.connect(DATABASE_URL) as connected:
        async with connected.sessions() as session, session.begin():
            await session.execute(text("TRUNCATE triggers, workflows, conversations CASCADE"))
        yield connected


async def age(store: Store, conversation_id: uuid.UUID, days: int) -> None:
    async with store.sessions() as session, session.begin():
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(updated_at=NOW - timedelta(days=days))
        )


async def ask(store: Store, conversation_id: uuid.UUID) -> int:
    item = await InboxStore(store.sessions).add(
        kind=APPROVAL, title="Run?", data={}, conversation_id=conversation_id, job_id="j"
    )
    return item.id


async def test_messages_move_the_read_and_reply_marks_and_reopen(store: Store) -> None:
    conversation = await store.create_conversation()
    await store.add_message(conversation.id, "user", "hello")
    await store.add_message(conversation.id, "assistant", "hi")
    replied = await store.conversation(conversation.id)
    assert replied is not None
    assert replied.read_at is not None
    assert replied.replied_at is not None
    assert replied.replied_at >= replied.read_at

    resolved = await store.resolve_conversation(conversation.id, ResolvedBy.AGENT, "Said hi.")
    assert resolved is not None
    assert (resolved.status, resolved.resolved_by, resolved.resolved_note) == (
        "resolved",
        "agent",
        "Said hi.",
    )
    assert await store.resolve_conversation(conversation.id, ResolvedBy.USER) is None

    await store.add_message(conversation.id, "user", "again")
    reopened = await store.conversation(conversation.id)
    assert reopened is not None
    assert (reopened.status, reopened.resolved_at, reopened.resolved_note) == ("open", None, None)


async def test_marking_read_and_filtering_by_status(store: Store) -> None:
    kept = await store.create_conversation("kept")
    done = await store.create_conversation("done")
    await store.resolve_conversation(done.id, ResolvedBy.USER)

    assert await store.mark_conversation_read(kept.id)
    assert not await store.mark_conversation_read(uuid.uuid4())
    assert [c.title for c in await store.conversations(status=Status.OPEN)] == ["kept"]
    assert [c.title for c in await store.conversations(status=Status.RESOLVED)] == ["done"]
    reopened = await store.reopen_conversation(done.id)
    assert reopened is not None
    assert reopened.status == "open"
    assert await store.reopen_conversation(uuid.uuid4()) is None


async def test_idle_threads_resolve_unless_an_approval_is_open(store: Store) -> None:
    old = await store.create_conversation("old")
    waiting = await store.create_conversation("waiting")
    fresh = await store.create_conversation("fresh")
    await age(store, old.id, 8)
    await age(store, waiting.id, 8)
    await age(store, fresh.id, 6)
    await ask(store, waiting.id)

    assert await store.resolve_idle_conversations(NOW - timedelta(days=7)) == 1

    rows = {c.title: c for c in await store.conversations()}
    assert (rows["old"].status, rows["old"].resolved_by) == ("resolved", "idle")
    assert rows["waiting"].status == "open"
    assert rows["fresh"].status == "open"


async def test_tasks_keep_their_order_and_feed_the_thread_facts(store: Store) -> None:
    tasks = TaskStore(store.sessions)
    conversation = await store.create_conversation()
    other = await store.create_conversation()
    first, second = await tasks.add(conversation.id, ["Read", "File"])
    [third] = await tasks.add(conversation.id, ["Send"], fixed=True)
    item_id = await ask(store, conversation.id)

    assert await tasks.set_status(conversation.id, first.id, TaskStatus.DONE) is not None
    assert await tasks.set_status(conversation.id, second.id, TaskStatus.DROPPED) is not None
    assert await tasks.set_status(other.id, third.id, TaskStatus.DONE) is None
    assert await tasks.get(other.id, third.id) is None

    listed = await tasks.tasks(conversation.id)
    assert [(t.title, t.status, t.fixed, t.position) for t in listed] == [
        ("Read", "done", False, 0),
        ("File", "dropped", False, 1),
        ("Send", "pending", True, 2),
    ]
    facts = await store.thread_facts([conversation.id, other.id])
    assert facts == {
        conversation.id: Facts(closed=2, needs=True, total=3),
        other.id: Facts(),
    }
    await InboxStore(store.sessions).resolve(item_id, "allow")
    assert (await store.thread_facts([conversation.id]))[conversation.id].needs is False
    assert await store.thread_facts([]) == {}


async def test_a_thread_holds_at_most_fifty_tasks(store: Store) -> None:
    tasks = TaskStore(store.sessions)
    conversation = await store.create_conversation()
    await tasks.add(conversation.id, [f"Task {n}" for n in range(50)])

    with pytest.raises(TaskLimitError):
        await tasks.add(conversation.id, ["One more"])

    assert len(await tasks.tasks(conversation.id)) == 50


async def test_deleting_a_conversation_deletes_its_tasks(store: Store) -> None:
    tasks = TaskStore(store.sessions)
    conversation = await store.create_conversation()
    await tasks.add(conversation.id, ["Read"])

    assert await store.delete_conversation(conversation.id)

    assert await tasks.tasks(conversation.id) == []


async def test_the_migration_marks_existing_conversations_open_and_read(store: Store) -> None:
    await asyncio.to_thread(command.downgrade, alembic_config(DATABASE_URL), "0014")
    conversation_id = uuid.uuid4()
    async with store.sessions() as session, session.begin():
        await session.execute(
            text("INSERT INTO conversations (id, title) VALUES (:id, 'before')"),
            {"id": conversation_id},
        )

    await asyncio.to_thread(migrate, DATABASE_URL)

    got = await store.conversation(conversation_id)
    assert got is not None
    assert (got.status, got.replied_at, got.read_at is not None) == ("open", None, True)
