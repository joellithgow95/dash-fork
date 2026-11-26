"""Workflows and their triggers, as the workflows API, the webhook and the worker read them."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dash.db import Conversation, Trigger, Workflow
from dash.workflows import TriggerKind


class WorkflowStore:
    """Workflows, the triggers that start them, and when each last ran."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._session = sessions

    async def workflows(self) -> Sequence[Workflow]:
        """Return every workflow, by id."""
        async with self._session() as session:
            return (await session.scalars(select(Workflow).order_by(Workflow.id))).all()

    async def get(self, workflow_id: int) -> Workflow | None:
        """Return the workflow with the given id, if there is one."""
        async with self._session() as session:
            return await session.get(Workflow, workflow_id)

    async def builtin(self, name: str) -> Workflow | None:
        """Return the built-in workflow with the given name, if it is stored."""
        async with self._session() as session:
            return await session.scalar(select(Workflow).where(Workflow.builtin == name))

    async def triggers(self, workflow_id: int | None = None) -> Sequence[Trigger]:
        """Return the triggers of the given workflow, or of every workflow, by id."""
        query = select(Trigger).order_by(Trigger.id)
        if workflow_id is not None:
            query = query.where(Trigger.workflow_id == workflow_id)
        async with self._session() as session:
            return (await session.scalars(query)).all()

    async def trigger(self, workflow_id: int, kind: TriggerKind) -> Trigger | None:
        """Return the workflow's first trigger of the given kind, if it has one."""
        query = (
            select(Trigger)
            .where(Trigger.workflow_id == workflow_id, Trigger.kind == kind.value)
            .order_by(Trigger.id)
            .limit(1)
        )
        async with self._session() as session:
            return await session.scalar(query)

    async def last_runs(self) -> dict[int, datetime]:
        """Return when each workflow's newest run started, for workflows that have run."""
        query = (
            select(Conversation.workflow_id, func.max(Conversation.created_at))
            .where(Conversation.workflow_id.is_not(None))
            .group_by(Conversation.workflow_id)
        )
        async with self._session() as session:
            return {rid: at for rid, at in (await session.execute(query)).all() if rid is not None}

    async def add(self, row: Workflow) -> Workflow:
        """Store the given workflow and return it with its id."""
        async with self._session() as session, session.begin():
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row

    async def update(self, workflow_id: int, **changes: Any) -> Workflow | None:
        """Change the given fields of a workflow and return it."""
        async with self._session() as session, session.begin():
            return (
                await session.scalars(
                    update(Workflow)
                    .where(Workflow.id == workflow_id)
                    .values({**changes, "updated_at": func.now()})
                    .returning(Workflow)
                    .execution_options(populate_existing=True)
                )
            ).one_or_none()

    async def delete(self, workflow_id: int) -> None:
        """Delete a workflow and its triggers, keeping the conversations it started."""
        async with self._session() as session, session.begin():
            await session.execute(delete(Workflow).where(Workflow.id == workflow_id))

    async def set_trigger_enabled(self, trigger_id: int, enabled: bool) -> Trigger | None:
        """Turn an event trigger on or off and return it. Schedules go through the routine rules."""
        async with self._session() as session, session.begin():
            return (
                await session.scalars(
                    update(Trigger)
                    .where(Trigger.id == trigger_id)
                    .values(enabled=enabled)
                    .returning(Trigger)
                    .execution_options(populate_existing=True)
                )
            ).one_or_none()
