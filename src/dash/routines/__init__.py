"""Workflows that run on a schedule, made by a person or by the agent.

A routine is a schedule trigger read together with its workflow (see `dash.workflows`). `schedule`
parses and steps cron and one-time schedules. `models` checks what clients send and `service`
applies the rules for creating and changing a routine. `db` stores routines and claims the due
ones, `api` serves them next to the built-in jobs that `builtin` describes.
"""

from datetime import UTC, datetime, timedelta

AGENT_EXPIRY = timedelta(days=7)
CLAIM_BATCH = 50
CURSOR_PREFIX = "routine:"
RUN_STALE = timedelta(hours=1)
USER_FLOOR_MINUTES = 5


def utcnow() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)
