"""The scheduled jobs Kubernetes runs, shown beside routines and never changed through them."""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel

from dash.queue import DREAM, UPDATE
from dash.routines.schedule import ScheduleError, next_cron_run, parse_zone


class BuiltinId(StrEnum):
    """The names of the built-in jobs."""

    DREAM = "dream"
    SCRAPE = "scrape"


class EntryKind(StrEnum):
    """What a listed entry is."""

    BUILTIN = "builtin"


class BuiltinSpec(BaseModel, frozen=True):
    """A built-in job: how to describe it, its cron schedule, and the timeline kind it leaves."""

    description: str
    id: BuiltinId
    name: str
    schedule: str
    timeline_kind: str


class Builtin(BaseModel):
    """A built-in job as the routines list shows it."""

    description: str
    id: BuiltinId
    kind: EntryKind = EntryKind.BUILTIN
    last_run: datetime | None
    name: str
    next_run: datetime | None
    schedule: str


def builtin_specs(scrape_schedule: str, dream_schedule: str) -> list[BuiltinSpec]:
    """Return the two built-in jobs with the schedules the cluster runs them on."""
    return [
        BuiltinSpec(
            description=(
                "Fetches each source whose own interval has passed and remembers anything new."
            ),
            id=BuiltinId.SCRAPE,
            name="Fetch ready sources",
            schedule=scrape_schedule,
            timeline_kind=UPDATE,
        ),
        BuiltinSpec(
            description=(
                "Reads recent conversations and memories each night and folds what matters "
                "into the wiki."
            ),
            id=BuiltinId.DREAM,
            name="Update the wiki",
            schedule=dream_schedule,
            timeline_kind=DREAM,
        ),
    ]


def next_scheduled(schedule: str, now: datetime) -> datetime | None:
    """Return when the cron schedule next matches in UTC, or None if it is empty or not valid."""
    try:
        return next_cron_run(schedule, parse_zone("UTC"), now)
    except ScheduleError:
        return None


def describe(spec: BuiltinSpec, last_run: datetime | None, now: datetime) -> Builtin:
    """Return the list entry for a built-in job."""
    return Builtin(
        description=spec.description,
        id=spec.id,
        last_run=last_run,
        name=spec.name,
        next_run=next_scheduled(spec.schedule, now.astimezone(UTC)),
        schedule=spec.schedule,
    )
