import uuid
from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dash.db import ThreadTask
from dash.threads import MAX_TASKS, TaskStatus


class TaskLimitError(ValueError):
    """Raised when adding tasks would take a thread past its cap."""


class TaskStore:
    """The tasks of each thread, in the order they were added."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._session = sessions

    async def tasks(self, conversation_id: uuid.UUID) -> Sequence[ThreadTask]:
        """Return the thread's tasks in order."""
        query = (
            select(ThreadTask)
            .where(ThreadTask.conversation_id == conversation_id)
            .order_by(ThreadTask.position, ThreadTask.id)
        )
        async with self._session() as session:
            return (await session.scalars(query)).all()

    async def add(
        self, conversation_id: uuid.UUID, titles: Sequence[str], *, fixed: bool = False
    ) -> list[ThreadTask]:
        """Append the given tasks to the thread, or raise TaskLimitError past the cap."""
        async with self._session() as session, session.begin():
            held = await session.scalar(
                select(func.count())
                .select_from(ThreadTask)
                .where(ThreadTask.conversation_id == conversation_id)
            )
            start = int(held or 0)
            if start + len(titles) > MAX_TASKS:
                raise TaskLimitError(f"A thread holds at most {MAX_TASKS} tasks.")
            rows = [
                ThreadTask(
                    conversation_id=conversation_id,
                    fixed=fixed,
                    position=start + offset,
                    status=TaskStatus.PENDING.value,
                    title=title,
                )
                for offset, title in enumerate(titles)
            ]
            session.add_all(rows)
            await session.flush()
        return rows

    async def get(self, conversation_id: uuid.UUID, task_id: int) -> ThreadTask | None:
        """Return the given task if it belongs to the thread."""
        query = select(ThreadTask).where(
            ThreadTask.id == task_id, ThreadTask.conversation_id == conversation_id
        )
        async with self._session() as session:
            return (await session.scalars(query)).one_or_none()

    async def set_status(
        self, conversation_id: uuid.UUID, task_id: int, status: TaskStatus
    ) -> ThreadTask | None:
        """Set the status of a task of the thread and return it, or None if it has no such task."""
        statement = (
            update(ThreadTask)
            .where(ThreadTask.id == task_id, ThreadTask.conversation_id == conversation_id)
            .values(status=status.value, updated_at=func.now())
            .returning(ThreadTask)
            .execution_options(populate_existing=True)
        )
        async with self._session() as session, session.begin():
            return (await session.scalars(statement)).one_or_none()
