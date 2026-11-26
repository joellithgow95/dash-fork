import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from sqlalchemy import select, text

from dash.db import Routine, Store, Trigger, alembic_config, migrate
from dash.inbox import APPROVAL
from dash.inbox.db import InboxStore
from dash.queue import RoutineFire
from dash.routines.db import RoutineStore

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")
NOW = datetime(2026, 11, 8, 12, tzinfo=UTC)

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


def due_routine(**fields: object) -> Routine:
    values: dict[str, Any] = {
        "name": "Build",
        "prompt": "Check the build.",
        "cron": "0 * * * *",
        "timezone": "UTC",
        "owner": "user",
        "mode": "fast_forward",
        "enabled": True,
        "labels": {"team": "ops"},
        "next_run_at": NOW - timedelta(minutes=1),
        **fields,
    }
    return Routine(**values)


async def test_a_routine_round_trips_and_a_fresh_one_has_its_defaults(store: Store) -> None:
    routines = RoutineStore(store.sessions)

    added = await routines.add(due_routine())
    got = await routines.get(added.id)

    assert got is not None
    assert (got.labels, got.timezone, got.created_at is not None) == ({"team": "ops"}, "UTC", True)
    assert await routines.count_agent_enabled() == 0


async def test_two_workers_claim_a_due_routine_once(store: Store) -> None:
    async with Store.connect(DATABASE_URL) as other:
        first, second = RoutineStore(store.sessions), RoutineStore(other.sessions)
        row = await first.add(due_routine())

        claims = await asyncio.gather(*(s.claim_due(NOW) for s in (first, second) * 4))

    fires = [fire for claim in claims for fire in claim]
    assert fires == [RoutineFire(due_at=NOW - timedelta(minutes=1), routine_id=row.id)]
    after = await first.get(row.id)
    assert after is not None
    assert after.next_run_at == datetime(2026, 11, 8, 13, tzinfo=UTC)


async def test_a_row_another_worker_has_locked_is_skipped_not_waited_for(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    row = await routines.add(due_routine())
    async with Store.connect(DATABASE_URL) as other, other.sessions() as session, session.begin():
        await session.execute(select(Trigger).where(Trigger.id == row.id).with_for_update())

        claimed = await asyncio.wait_for(routines.claim_due(NOW), timeout=10)

    assert claimed == []
    assert len(await routines.claim_due(NOW)) == 1


async def test_a_one_time_routine_is_disabled_when_claimed(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    row = await routines.add(due_routine(cron=None, run_at=NOW - timedelta(days=2)))

    fires = await routines.claim_due(NOW)

    after = await routines.get(row.id)
    assert after is not None
    assert (len(fires), after.enabled, after.next_run_at) == (1, False, None)


async def test_a_paused_expired_or_future_routine_is_not_claimed(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    await routines.add(due_routine(enabled=False))
    await routines.add(due_routine(expires_at=NOW - timedelta(seconds=1)))
    await routines.add(due_routine(next_run_at=NOW + timedelta(minutes=1)))

    assert await routines.claim_due(NOW) == []


async def test_only_one_run_holds_a_routine_and_an_open_approval_counts_as_running(
    store: Store,
) -> None:
    routines, inbox = RoutineStore(store.sessions), InboxStore(store.sessions)
    row = await routines.add(due_routine())

    assert await routines.begin_run(row.id, "a", NOW)
    assert not await routines.begin_run(row.id, "b", NOW)
    assert await routines.is_running(row.id, NOW)
    assert not await routines.is_running(row.id, NOW + timedelta(hours=2))
    await routines.end_run(row.id, "a")
    conversation = await store.create_conversation("run", routine_id=row.id)
    item = await inbox.add(
        kind=APPROVAL, title="t", data={}, conversation_id=conversation.id, job_id="a"
    )
    assert not await routines.begin_run(row.id, "c", NOW)
    await inbox.resolve(item.id, "allow")

    assert await routines.begin_run(row.id, "c", NOW)


async def test_deleting_a_routine_keeps_its_conversations(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    row = await routines.add(due_routine())
    conversation = await store.create_conversation("run", routine_id=row.id)

    assert await routines.delete(row.id)

    kept = await store.conversation(conversation.id)
    assert kept is not None
    assert kept.routine_id is None


async def test_the_migration_goes_down_and_up_again(store: Store) -> None:
    await asyncio.to_thread(command.downgrade, alembic_config(DATABASE_URL), "0011")
    await asyncio.to_thread(migrate, DATABASE_URL)

    assert await RoutineStore(store.sessions).routines() == []
