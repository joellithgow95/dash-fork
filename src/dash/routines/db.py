"""Routines: schedule triggers read with their workflows, and the claim that starts them."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    ColumnElement,
    DateTime,
    Select,
    and_,
    column,
    delete,
    exists,
    func,
    or_,
    select,
    update,
    values,
)
from sqlalchemy import (
    cast as sql_cast,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dash.db import Conversation, InboxItem, Routine, TimelineEntry, Trigger, Workflow
from dash.inbox import APPROVAL, OPEN
from dash.queue import RoutineFire
from dash.routines import CLAIM_BATCH, RUN_STALE
from dash.routines.schedule import following_run, parse_zone
from dash.workflows import Owner, TriggerKind

# A routine's fields that live on its workflow, by the name the workflow stores each one under.
WORKFLOW_FIELDS = {
    "labels": "labels",
    "mode": "mode",
    "name": "name",
    "prompt": "instructions",
}


def run_in_progress(now: datetime) -> ColumnElement[bool]:
    """Return the condition that a trigger has a run going: a fresh marker or an open approval."""
    marked = and_(Trigger.run_job_id.is_not(None), Trigger.run_started_at >= now - RUN_STALE)
    waiting = exists().where(
        Conversation.routine_id == Trigger.id,
        InboxItem.conversation_id == Conversation.id,
        InboxItem.kind == APPROVAL,
        InboxItem.status == OPEN,
    )
    return or_(marked, waiting)


def schedules() -> Select[Trigger, Workflow]:
    """Return the query for schedule triggers joined to their workflows, by id."""
    return (
        select(Trigger, Workflow)
        .join(Workflow, Workflow.id == Trigger.workflow_id)
        .where(Trigger.kind == TriggerKind.SCHEDULE.value)
        .order_by(Trigger.id)
    )


def as_routine(trigger: Trigger, workflow: Workflow) -> Routine:
    """Return the routine a schedule trigger and its workflow make."""
    return Routine(
        created_at=trigger.created_at,
        cron=trigger.cron,
        enabled=trigger.enabled,
        expires_at=trigger.expires_at,
        id=trigger.id,
        labels=workflow.labels,
        last_run_at=trigger.last_run_at,
        mode=workflow.mode,
        name=workflow.name,
        next_run_at=trigger.next_run_at,
        owner=trigger.owner,
        prompt=workflow.instructions,
        workflow_id=workflow.id,
        run_at=trigger.run_at,
        run_job_id=trigger.run_job_id,
        run_started_at=trigger.run_started_at,
        timezone=trigger.timezone,
    )


class RoutineStore:
    """Routines, and the claim that starts each due one once."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._session = sessions

    async def routines(self) -> list[Routine]:
        """Return every routine."""
        async with self._session() as session:
            return [as_routine(t, r) for t, r in (await session.execute(schedules())).all()]

    async def page(self, after_id: int, limit: int, enabled: bool | None = None) -> list[Routine]:
        """Return up to `limit` routines with an id above `after_id`, by id."""
        query = schedules().where(Trigger.id > after_id).limit(limit)
        if enabled is not None:
            query = query.where(Trigger.enabled == enabled)
        async with self._session() as session:
            return [as_routine(t, r) for t, r in (await session.execute(query)).all()]

    async def count(self, enabled: bool | None = None) -> int:
        """Return how many routines match the given enabled filter."""
        query = (
            select(func.count())
            .select_from(Trigger)
            .where(Trigger.kind == TriggerKind.SCHEDULE.value)
        )
        if enabled is not None:
            query = query.where(Trigger.enabled == enabled)
        async with self._session() as session:
            return await session.scalar(query) or 0

    async def count_agent_enabled(self) -> int:
        """Return how many enabled routines the agent made."""
        query = (
            select(func.count())
            .select_from(Trigger)
            .where(
                Trigger.kind == TriggerKind.SCHEDULE.value,
                Trigger.owner == Owner.AGENT.value,
                Trigger.enabled.is_(True),
            )
        )
        async with self._session() as session:
            return await session.scalar(query) or 0

    async def get(self, routine_id: int) -> Routine | None:
        """Return the routine with the given id, if there is one."""
        async with self._session() as session:
            found = (await session.execute(schedules().where(Trigger.id == routine_id))).first()
        return None if found is None else as_routine(*found)

    async def workflow_exists(self, workflow_id: int) -> bool:
        """Return True if there is a workflow with the given id."""
        async with self._session() as session:
            return await session.get(Workflow, workflow_id) is not None

    async def add(self, row: Routine) -> Routine:
        """Store the given routine and return it with its id.

        Without a `workflow_id` the routine's name, prompt, mode, labels and notify flag become a
        new workflow that the trigger owns. With one, only the trigger is added.
        """
        async with self._session() as session, session.begin():
            owns = row.workflow_id is None
            workflow_id = row.workflow_id
            if workflow_id is None:
                workflow = Workflow(
                    instructions=row.prompt,
                    labels=row.labels,
                    mode=row.mode,
                    name=row.name,
                    owner=row.owner,
                )
                session.add(workflow)
                await session.flush()
                workflow_id = workflow.id
            trigger = Trigger(
                cron=row.cron,
                enabled=row.enabled,
                expires_at=row.expires_at,
                kind=TriggerKind.SCHEDULE.value,
                next_run_at=row.next_run_at,
                owner=row.owner,
                owns_workflow=owns,
                workflow_id=workflow_id,
                run_at=row.run_at,
                timezone=row.timezone,
            )
            session.add(trigger)
            await session.flush()
            trigger_id = trigger.id
        found = await self.get(trigger_id)
        if found is None:
            raise LookupError(f"routine {trigger_id} vanished as it was added")
        return found

    async def update(self, routine_id: int, **changes: Any) -> Routine | None:
        """Change the given fields of a routine, on its trigger or its workflow, and return it."""
        workflow_changes = {
            WORKFLOW_FIELDS[k]: v for k, v in changes.items() if k in WORKFLOW_FIELDS
        }
        trigger_changes = {k: v for k, v in changes.items() if k not in WORKFLOW_FIELDS}
        async with self._session() as session, session.begin():
            trigger = await session.get(Trigger, routine_id)
            if trigger is None or trigger.kind != TriggerKind.SCHEDULE.value:
                return None
            if trigger_changes:
                await session.execute(
                    update(Trigger).where(Trigger.id == routine_id).values(trigger_changes)
                )
            if workflow_changes:
                await session.execute(
                    update(Workflow)
                    .where(Workflow.id == trigger.workflow_id)
                    .values({**workflow_changes, "updated_at": func.now()})
                )
        return await self.get(routine_id)

    async def delete(self, routine_id: int) -> bool:
        """Delete a routine's trigger, and its workflow if the trigger made it and was its last one.

        Return True if the routine existed.
        """
        async with self._session() as session, session.begin():
            trigger = await session.get(Trigger, routine_id)
            if trigger is None or trigger.kind != TriggerKind.SCHEDULE.value:
                return False
            workflow_id, owns = trigger.workflow_id, trigger.owns_workflow
            await session.execute(delete(Trigger).where(Trigger.id == routine_id))
            others = await session.scalar(
                select(func.count()).select_from(Trigger).where(Trigger.workflow_id == workflow_id)
            )
            if owns and not others:
                await session.execute(
                    delete(Workflow).where(Workflow.id == workflow_id, Workflow.builtin.is_(None))
                )
        return True

    async def claim_due(self, now: datetime) -> list[RoutineFire]:
        """Move each due routine to its next run in one statement and return the fires it won.

        The statement only touches a row whose next run is still the time it was read at, and
        skips rows another worker has locked, so each due time is claimed by one worker.
        """
        async with self._session() as session:
            due = (
                await session.scalars(
                    select(Trigger)
                    .where(
                        Trigger.kind == TriggerKind.SCHEDULE.value,
                        Trigger.enabled.is_(True),
                        Trigger.next_run_at <= now,
                        or_(Trigger.expires_at.is_(None), Trigger.expires_at > now),
                    )
                    .order_by(Trigger.next_run_at)
                    .limit(CLAIM_BATCH)
                )
            ).all()
        if not due:
            return []
        steps = [
            (t.id, t.next_run_at, following_run(t.cron, parse_zone(t.timezone), now)) for t in due
        ]
        plans = values(
            column("id", BigInteger),
            column("expected", DateTime(timezone=True)),
            column("following", DateTime(timezone=True)),
            column("keep", Boolean),
            name="plans",
        ).data(
            [
                (tid, expected, following, following is not None)
                for tid, expected, following in steps
            ]
        )
        claim = (
            update(Trigger)
            .where(
                Trigger.id == plans.c.id,
                Trigger.next_run_at == plans.c.expected,
                Trigger.id.in_(
                    select(Trigger.id)
                    .where(Trigger.id.in_([t.id for t in due]))
                    .with_for_update(skip_locked=True)
                ),
            )
            .values(
                next_run_at=sql_cast(plans.c.following, DateTime(timezone=True)),
                enabled=sql_cast(plans.c.keep, Boolean),
            )
            .returning(Trigger.id, plans.c.expected)
            .execution_options(synchronize_session=False)
        )
        async with self._session() as session, session.begin():
            claimed = (await session.execute(claim)).all()
        return [
            RoutineFire(due_at=expected, routine_id=routine_id) for routine_id, expected in claimed
        ]

    async def begin_run(self, routine_id: int, job_id: str, now: datetime) -> bool:
        """Mark a run of the routine as started. Return False if another run is going."""
        statement = (
            update(Trigger)
            .where(
                Trigger.id == routine_id,
                or_(Trigger.run_job_id == job_id, ~run_in_progress(now)),
            )
            .values(run_job_id=job_id, run_started_at=now, last_run_at=now)
            .returning(Trigger.id)
            .execution_options(synchronize_session=False)
        )
        async with self._session() as session, session.begin():
            return (await session.scalars(statement)).one_or_none() is not None

    async def end_run(self, routine_id: int, job_id: str) -> None:
        """Clear the marker the given run set on its routine."""
        async with self._session() as session, session.begin():
            await session.execute(
                update(Trigger)
                .where(Trigger.id == routine_id, Trigger.run_job_id == job_id)
                .values(run_job_id=None, run_started_at=None)
                .execution_options(synchronize_session=False)
            )

    async def is_running(self, routine_id: int, now: datetime) -> bool:
        """Return True if the routine has a run going or waiting for an approval."""
        query = select(Trigger.id).where(Trigger.id == routine_id, run_in_progress(now))
        async with self._session() as session:
            return await session.scalar(query) is not None

    async def last_job_at(self, kind: str) -> datetime | None:
        """Return when the newest Live timeline entry of the given kind was recorded."""
        async with self._session() as session:
            return await session.scalar(
                select(func.max(TimelineEntry.created_at)).where(TimelineEntry.kind == kind)
            )
