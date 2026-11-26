"""The rules for creating and changing routines, shared by the API and the agent's tools."""

from datetime import datetime
from typing import Any, Protocol

from dash.db import Routine
from dash.routines import AGENT_EXPIRY, USER_FLOOR_MINUTES
from dash.routines.models import NewRoutine, RoutineChange, RoutineLimits
from dash.routines.schedule import (
    as_utc,
    first_run,
    parse_zone,
    shortest_gap,
)
from dash.workflows import Owner


class RoutineRefusedError(ValueError):
    """A request the rules turn down, with the reason to show."""


class RoutineRows(Protocol):
    async def add(self, row: Routine) -> Routine: ...
    async def count_agent_enabled(self) -> int: ...
    async def get(self, routine_id: int) -> Routine | None: ...
    async def workflow_exists(self, workflow_id: int) -> bool: ...
    async def update(self, routine_id: int, **values: Any) -> Routine | None: ...


def check_floor(cron: str | None, zone_name: str, now: datetime, floor_minutes: int) -> None:
    """Refuse a cron schedule that matches more often than the floor."""
    if cron is None:
        return
    gap = shortest_gap(cron, parse_zone(zone_name), now)
    minutes = gap.total_seconds() / 60
    if minutes < floor_minutes:
        raise RoutineRefusedError(
            f"That schedule runs every {minutes:g} minutes, below the {floor_minutes}-minute floor."
        )


def check_future(run_at: datetime | None, now: datetime) -> None:
    """Refuse a one-time schedule that has already passed."""
    if run_at is not None and run_at <= now:
        raise RoutineRefusedError("The run_at time has already passed.")


async def create_routine(
    store: RoutineRows, spec: NewRoutine, owner: Owner, limits: RoutineLimits, now: datetime
) -> Routine:
    """Store the given routine for the owner, or raise if the rules turn it down."""
    zone_name = spec.timezone or limits.timezone
    zone = parse_zone(zone_name)
    run_at = None if spec.run_at is None else as_utc(spec.run_at, zone)
    check_future(run_at, now)
    floor = limits.agent_floor_minutes if owner == Owner.AGENT else USER_FLOOR_MINUTES
    check_floor(spec.cron, zone_name, now, floor)
    if owner == Owner.AGENT and await store.count_agent_enabled() >= limits.agent_max:
        raise RoutineRefusedError(f"There are already {limits.agent_max} enabled agent routines.")
    if spec.workflow_id is not None and not await store.workflow_exists(spec.workflow_id):
        raise RoutineRefusedError(f"There is no workflow {spec.workflow_id}.")
    expires = owner == Owner.AGENT and spec.cron is not None
    return await store.add(
        Routine(
            cron=spec.cron,
            enabled=True,
            expires_at=now + AGENT_EXPIRY if expires else None,
            labels=spec.labels,
            mode=spec.mode.value,
            name=spec.name or "",
            next_run_at=first_run(spec.cron, run_at, zone, now),
            owner=owner.value,
            prompt=spec.prompt or "",
            workflow_id=spec.workflow_id,
            run_at=run_at,
            timezone=zone_name,
        )
    )


def expiry_after_change(
    row: Routine, cron: str | None, change: RoutineChange, now: datetime
) -> datetime | None:
    """Return the expiry a changed routine has: renewed on request, and none without a cron."""
    if cron is None:
        return None
    if change.renew or (row.owner == Owner.AGENT and row.expires_at is None):
        return now + AGENT_EXPIRY
    return row.expires_at


async def change_routine(
    store: RoutineRows, routine_id: int, change: RoutineChange, now: datetime
) -> Routine | None:
    """Apply a person's change to a routine, or return None if there is no such routine."""
    row = await store.get(routine_id)
    if row is None:
        return None
    if change.renew and (row.owner != Owner.AGENT or row.expires_at is None):
        raise RoutineRefusedError("That routine does not expire.")
    zone_name = change.timezone or row.timezone
    zone = parse_zone(zone_name)
    reschedules = change.cron is not None or change.run_at is not None
    cron = change.cron if reschedules else row.cron
    run_at = row.run_at
    if reschedules:
        run_at = None if change.run_at is None else as_utc(change.run_at, zone)
        check_future(run_at, now)
    if reschedules or change.timezone is not None:
        check_floor(cron, zone_name, now, USER_FLOOR_MINUTES)
    enabled = row.enabled if change.enabled is None else change.enabled
    values: dict[str, Any] = {
        **change.model_dump(
            mode="json",
            include={"labels", "mode", "name", "prompt"},
            exclude_none=True,
        ),
        "cron": cron,
        "enabled": enabled,
        "expires_at": expiry_after_change(row, cron, change, now),
        "run_at": run_at,
        "timezone": zone_name,
    }
    retimed = reschedules or change.timezone is not None or change.renew or bool(change.enabled)
    if not enabled:
        values["next_run_at"] = None
    elif retimed:
        values["next_run_at"] = first_run(cron, run_at, zone, now)
    return await store.update(routine_id, **values)
