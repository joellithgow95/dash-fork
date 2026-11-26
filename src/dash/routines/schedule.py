"""Cron and one-time schedules, evaluated on local wall-clock time in a routine's zone."""

import contextlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import islice, pairwise
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, croniter

CRON_FIELDS = 5
FLOOR_SAMPLES = 24


class ScheduleError(ValueError):
    """A schedule or zone that cannot be used."""


def parse_zone(name: str) -> ZoneInfo:
    """Return the IANA zone with the given name."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as ex:
        raise ScheduleError(f"{name!r} is not an IANA time zone.") from ex


def next_cron_run(expression: str, zone: ZoneInfo, after: datetime) -> datetime:
    """Return the first time in UTC the cron expression matches after the given moment."""
    if len(expression.split()) != CRON_FIELDS or not croniter.is_valid(expression):
        raise ScheduleError(f"{expression!r} is not a five-field cron expression.")
    local = after.astimezone(zone).replace(tzinfo=None)
    try:
        following = croniter(expression, local).get_next(datetime)
    except CroniterBadDateError as ex:
        raise ScheduleError(f"{expression!r} never matches a date.") from ex
    return following.replace(tzinfo=zone).astimezone(UTC)


def upcoming(expression: str, zone: ZoneInfo, after: datetime) -> Iterator[datetime]:
    """Yield the times the cron expression matches after the given moment, until it has none."""
    with contextlib.suppress(ScheduleError):
        while True:
            after = next_cron_run(expression, zone, after)
            yield after


def shortest_gap(expression: str, zone: ZoneInfo, after: datetime) -> timedelta:
    """Return the shortest gap between the next few matches of the cron expression."""
    runs = list(islice(upcoming(expression, zone, after), FLOOR_SAMPLES + 1))
    return min((b - a for a, b in pairwise(runs)), default=timedelta.max)


def first_run(cron: str | None, run_at: datetime | None, zone: ZoneInfo, now: datetime) -> datetime:
    """Return when a new schedule first fires: its one time, or the next cron match."""
    if run_at is not None:
        return run_at
    if cron is None:
        raise ScheduleError("A routine needs a cron expression or a run_at time.")
    return next_cron_run(cron, zone, now)


def following_run(cron: str | None, zone: ZoneInfo, now: datetime) -> datetime | None:
    """Return when a fired schedule fires next, or None for a one-time or finished schedule."""
    if cron is None:
        return None
    try:
        return next_cron_run(cron, zone, now)
    except ScheduleError:
        return None


def as_utc(when: datetime, zone: ZoneInfo) -> datetime:
    """Return the given time in UTC, reading a time with no zone as local time in the given zone."""
    return (
        when.replace(tzinfo=zone).astimezone(UTC) if when.tzinfo is None else when.astimezone(UTC)
    )
