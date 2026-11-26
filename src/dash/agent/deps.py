"""What every tool can see during a turn."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from dash.agent.workspace import DEFAULT_PROFILE
from dash.modes import DEFAULT_MODE, Mode

EventEmitter = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass(frozen=True)
class Approval:
    """A saved rule: a tool, and the exact arguments it covers, or any when `args` is empty."""

    tool: str
    args: dict[str, Any]

    def covers(self, tool: str, args: dict[str, Any]) -> bool:
        """Return True if a call to the given tool with the given arguments needs no asking."""
        return self.tool == tool and (not self.args or self.args == args)


@dataclass(frozen=True)
class TurnDeps:
    """A turn's conversation, job, mode, profile, tool limits and saved rules."""

    conversation_id: uuid.UUID
    job_id: str
    approved: tuple[Approval, ...] = ()
    mode: Mode = DEFAULT_MODE
    profile: str = DEFAULT_PROFILE
    tools: frozenset[str] | None = None
    withheld: frozenset[str] = frozenset()
    on_event: EventEmitter | None = None

    async def emit(self, kind: str, **data: Any) -> None:
        """Emit a turn event to the live stream and message trail when a handler is attached."""
        if self.on_event is not None:
            await self.on_event(kind, data)
