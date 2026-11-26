"""What every tool can see during a turn."""

import uuid
from dataclasses import dataclass
from typing import Any

from dash.agent.workspace import DEFAULT_PROFILE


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
    """The conversation, job and workspace profile of a turn, and the calls saved rules allow."""

    conversation_id: uuid.UUID
    job_id: str
    approved: tuple[Approval, ...] = ()
    profile: str = DEFAULT_PROFILE
