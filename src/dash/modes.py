"""How a conversation decides which tool calls need a person."""

from enum import StrEnum


class Mode(StrEnum):
    """A conversation's approval behaviour."""

    AUTO = "auto"
    DANGEROUSLY_SKIP = "dangerously_skip"
    FAST_FORWARD = "fast_forward"
    MANUAL = "manual"
    PLAN = "plan"


DEFAULT_MODE = Mode.FAST_FORWARD

PLAN_HINT = (
    "This conversation is in plan mode. Tools that change anything are withheld until the person "
    "approves a plan. Investigate with the tools you have, then propose a concrete plan and ask "
    "the person to approve it."
)


def effective_mode(mode: Mode, *, allow_skip: bool) -> Mode:
    """Return the mode a turn runs under, with a disallowed `dangerously_skip` as the default."""
    return DEFAULT_MODE if mode == Mode.DANGEROUSLY_SKIP and not allow_skip else mode
