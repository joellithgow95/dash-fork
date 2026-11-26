import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from sqlalchemy import func, select, text

from dash.db import Routine, Store, Trigger, Workflow, alembic_config, migrate
from dash.origin import Origin
from dash.routines.db import RoutineStore
from dash.workflows import PR_REVIEW, Owner, TriggerKind
from dash.workflows.db import WorkflowStore

DATABASE_URL = os.environ.get("DASH_TEST_DATABASE_URL", "")
NOW = datetime(2026, 11, 8, 12, tzinfo=UTC)
# What migration 0016 adds to a routine that sent every final reply.
SEND_REPLY = "When you finish, send me your final reply with leave_message."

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


def routine(**fields: object) -> Routine:
    values: dict[str, Any] = {
        "cron": "0 * * * *",
        "labels": {"team": "ops"},
        "name": "Build",
        "next_run_at": NOW - timedelta(minutes=1),
        "prompt": "Check the build.",
        "timezone": "UTC",
        **fields,
    }
    return Routine(**values)


async def count(store: Store, model: type[Workflow] | type[Trigger]) -> int:
    async with store.sessions() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_the_migration_splits_a_routine_and_seeds_the_review_workflow(store: Store) -> None:
    config = alembic_config(DATABASE_URL)
    await asyncio.to_thread(command.downgrade, config, "0015")
    conversation_id = uuid.uuid4()
    async with store.sessions() as session, session.begin():
        routine_id = await session.scalar(
            text(
                "INSERT INTO routines (name, prompt, cron, timezone, owner, enabled, "
                "notify_always, labels, mode) VALUES ('Build', 'Check the build.', '0 * * * *', "
                "'UTC', 'agent', true, true, '{\"team\": \"ops\"}', 'auto') RETURNING id"
            )
        )
        await session.execute(
            text(
                "INSERT INTO conversations (id, title, origin, routine_id) "
                "VALUES (:id, 'Build', 'routine', :routine)"
            ),
            {"id": conversation_id, "routine": routine_id},
        )

    await asyncio.to_thread(migrate, DATABASE_URL)

    got = await RoutineStore(store.sessions).get(routine_id)
    assert got is not None
    assert (got.name, got.prompt, got.cron, got.mode, got.owner) == (
        "Build",
        f"Check the build.\n\n{SEND_REPLY}",
        "0 * * * *",
        "auto",
        "agent",
    )
    assert got.labels == {"team": "ops"}
    workflows = WorkflowStore(store.sessions)
    review = await workflows.builtin(PR_REVIEW)
    assert review is not None
    github = await workflows.trigger(review.id, TriggerKind.GITHUB)
    assert github is not None
    assert github.enabled
    assert [r.name for r in await workflows.workflows()] == ["Build", review.name]
    kept = await store.conversation(conversation_id)
    assert kept is not None
    assert kept.workflow_id == got.workflow_id

    await asyncio.to_thread(command.downgrade, config, "0015")
    async with store.sessions() as session:
        back = (await session.execute(text("SELECT prompt, notify_always FROM routines"))).one()
    assert tuple(back) == ("Check the build.", True)


async def test_the_migration_goes_down_to_routines_and_up_again(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    added = await routines.add(routine())

    await asyncio.to_thread(command.downgrade, alembic_config(DATABASE_URL), "0015")
    async with store.sessions() as session:
        back = (await session.execute(text("SELECT id, name, prompt FROM routines"))).all()
    assert [tuple(row) for row in back] == [(added.id, "Build", "Check the build.")]

    await asyncio.to_thread(migrate, DATABASE_URL)

    again = await routines.get(added.id)
    assert again is not None
    assert (again.name, again.prompt) == ("Build", "Check the build.")
    review = await WorkflowStore(store.sessions).builtin(PR_REVIEW)
    assert review is not None


async def test_a_routine_made_with_a_prompt_makes_its_workflow(store: Store) -> None:
    routines = RoutineStore(store.sessions)

    added = await routines.add(routine())

    workflow = await WorkflowStore(store.sessions).get(added.workflow_id or 0)
    assert workflow is not None
    assert (workflow.name, workflow.instructions, workflow.labels) == (
        "Build",
        "Check the build.",
        {"team": "ops"},
    )
    assert (added.name, added.prompt, added.workflow_id) == (
        "Build",
        "Check the build.",
        workflow.id,
    )


async def test_scheduling_an_existing_workflow_adds_only_a_trigger(store: Store) -> None:
    workflows, routines = WorkflowStore(store.sessions), RoutineStore(store.sessions)
    workflow = await workflows.add(
        Workflow(name="Paper", instructions="Make it.", owner=Owner.USER)
    )

    added = await routines.add(routine(workflow_id=workflow.id, name="", prompt=""))

    assert (added.name, added.prompt) == ("Paper", "Make it.")
    assert await count(store, Workflow) == 1


async def test_renaming_a_routine_renames_its_workflow(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    added = await routines.add(routine())

    changed = await routines.update(added.id, name="Nightly build", enabled=False)

    assert changed is not None
    assert (changed.name, changed.enabled) == ("Nightly build", False)
    workflow = await WorkflowStore(store.sessions).get(added.workflow_id or 0)
    assert workflow is not None
    assert workflow.name == "Nightly build"


async def test_deleting_the_routine_that_made_a_workflow_deletes_both(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    added = await routines.add(routine())

    assert await routines.delete(added.id)

    assert (await count(store, Trigger), await count(store, Workflow)) == (0, 0)


async def test_deleting_one_of_two_schedules_keeps_the_workflow(store: Store) -> None:
    routines = RoutineStore(store.sessions)
    first = await routines.add(routine())
    second = await routines.add(routine(workflow_id=first.workflow_id, cron="0 18 * * *"))

    assert await routines.delete(first.id)

    assert await routines.get(second.id) is not None
    assert await count(store, Workflow) == 1


async def test_a_workflow_lists_its_triggers_and_when_it_last_ran(store: Store) -> None:
    workflows, routines = WorkflowStore(store.sessions), RoutineStore(store.sessions)
    added = await routines.add(routine())
    workflow_id = added.workflow_id or 0
    await store.create_conversation("run", origin=Origin.WORKFLOW, workflow_id=workflow_id)

    [trigger] = await workflows.triggers(workflow_id)
    last = await workflows.last_runs()

    assert (trigger.id, trigger.kind) == (added.id, TriggerKind.SCHEDULE)
    assert set(last) == {workflow_id}


async def test_deleting_a_workflow_deletes_its_triggers_and_keeps_its_runs(store: Store) -> None:
    workflows, routines = WorkflowStore(store.sessions), RoutineStore(store.sessions)
    added = await routines.add(routine())
    run = await store.create_conversation(
        "run", origin=Origin.ROUTINE, workflow_id=added.workflow_id, routine_id=added.id
    )

    await workflows.delete(added.workflow_id or 0)

    assert await routines.get(added.id) is None
    kept = await store.conversation(run.id)
    assert kept is not None
    assert (kept.workflow_id, kept.routine_id) == (None, None)


async def test_an_event_trigger_is_switched_off(store: Store) -> None:
    await asyncio.to_thread(command.downgrade, alembic_config(DATABASE_URL), "0015")
    await asyncio.to_thread(migrate, DATABASE_URL)
    workflows = WorkflowStore(store.sessions)
    review = await workflows.builtin(PR_REVIEW)
    assert review is not None
    github = await workflows.trigger(review.id, TriggerKind.GITHUB)
    assert github is not None

    off = await workflows.set_trigger_enabled(github.id, False)

    assert off is not None
    assert not off.enabled
