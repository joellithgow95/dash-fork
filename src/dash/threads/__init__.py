"""Threads: a conversation's status, the state derived from it, and its task list.

`db` stores tasks. A conversation's own status lives with the conversation in `dash.db`.
`models` holds what the API and the agent's tools return, and derives a thread's state.
"""

from dataclasses import dataclass
from enum import StrEnum

DEFAULT_IDLE_DAYS = 7
MAX_NEW_TASKS = 20
MAX_NOTE_CHARS = 500
MAX_TASKS = 50
MAX_TITLE_CHARS = 200

THREAD_HINT = (
    "This conversation is a thread with an end. For work with more than a couple of steps, list "
    "the steps with add_tasks and keep them current with update_task: the person sees the list "
    "as your progress. The thread resolves by itself when every task is closed. With no task "
    "list, call resolve_thread once the request is finished and nothing is left for you to do. "
    "A new message reopens a resolved thread, so do not ask before resolving. Use leave_message "
    "for a finding worth keeping, never just to say you are done."
)


class Status(StrEnum):
    """Whether a thread is still going."""

    OPEN = "open"
    RESOLVED = "resolved"


class State(StrEnum):
    """What a thread is doing right now, derived when it is read."""

    IDLE = "idle"
    NEEDS_YOU = "needs_you"
    RESOLVED = "resolved"
    UNREAD = "unread"
    WORKING = "working"


class ResolvedBy(StrEnum):
    """What resolved a thread."""

    AGENT = "agent"
    IDLE = "idle"
    RUN = "run"
    TASKS = "tasks"
    USER = "user"


class TaskStatus(StrEnum):
    """How far a task has got."""

    DONE = "done"
    DROPPED = "dropped"
    IN_PROGRESS = "in_progress"
    PENDING = "pending"


CLOSED = frozenset({TaskStatus.DONE, TaskStatus.DROPPED})


@dataclass(frozen=True)
class Facts:
    """What other tables say about a thread: an open approval, and its task counts."""

    closed: int = 0
    needs: bool = False
    total: int = 0
