"""What the API and the agent's tools return for a thread, and how its state is derived."""

from typing import Self

from pydantic import BaseModel

from dash.db import Conversation, ThreadTask
from dash.threads import CLOSED, Facts, State, Status, TaskStatus


class TaskOut(BaseModel):
    """A task as the API and the agent's tools show it."""

    fixed: bool
    id: int
    position: int
    status: TaskStatus
    title: str

    @classmethod
    def from_row(cls, row: ThreadTask) -> Self:
        """Return the given task row."""
        return cls(
            fixed=row.fixed,
            id=row.id,
            position=row.position,
            status=TaskStatus(row.status),
            title=row.title,
        )


def is_open(task: ThreadTask) -> bool:
    """Return True if the task is neither done nor dropped."""
    return TaskStatus(task.status) not in CLOSED


def render_tasks(tasks: list[ThreadTask]) -> str | None:
    """Return the task list as the lines a turn's instructions carry, or None for no tasks."""
    if not tasks:
        return None
    lines = [
        f"- #{task.id} [{task.status}] {task.title}{' (fixed)' if task.fixed else ''}"
        for task in tasks
    ]
    return "Tasks in this thread:\n" + "\n".join(lines)


def state_of(conversation: Conversation, facts: Facts, *, working: bool) -> State:
    """Return the state of a thread from its row, its approvals and tasks, and the queue."""
    if conversation.status == Status.RESOLVED:
        return State.RESOLVED
    if facts.needs:
        return State.NEEDS_YOU
    if working:
        return State.WORKING
    replied, read = conversation.replied_at, conversation.read_at
    if replied is not None and (read is None or replied > read):
        return State.UNREAD
    return State.IDLE
