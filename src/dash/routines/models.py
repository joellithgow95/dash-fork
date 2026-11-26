"""What clients send to make or change a routine, and what they get back."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from dash.db import Routine
from dash.modes import DEFAULT_MODE, Mode
from dash.routines.schedule import next_cron_run, parse_zone
from dash.workflows import MAX_INSTRUCTION_CHARS, MAX_NAME_CHARS, Owner

RoutineMode = Literal[Mode.AUTO, Mode.FAST_FORWARD, Mode.MANUAL]


def check_cron(expression: str) -> str:
    """Return the cron expression if it has five fields and matches some date."""
    next_cron_run(expression, parse_zone("UTC"), datetime.now(UTC))
    return expression


def check_zone(name: str) -> str:
    """Return the zone name if it is an IANA zone."""
    parse_zone(name)
    return name


Cron = Annotated[str, AfterValidator(check_cron)]
Zone = Annotated[str, AfterValidator(check_zone)]


class NewRoutine(BaseModel):
    """A routine to create. The schedule is a cron expression or a one-time `run_at`.

    A name and prompt make a workflow for it. A `workflow_id` schedules an existing workflow
    instead, and then the workflow's own mode, labels and notify flag apply.
    """

    cron: Cron | None = None
    labels: dict[str, Any] = Field(default_factory=dict[str, Any])
    mode: RoutineMode = DEFAULT_MODE
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME_CHARS)
    prompt: str | None = Field(default=None, min_length=1, max_length=MAX_INSTRUCTION_CHARS)
    run_at: datetime | None = None
    timezone: Zone | None = None
    workflow_id: int | None = None

    @model_validator(mode="after")
    def one_schedule(self) -> Self:
        """Reject a routine with both schedules or with neither."""
        if (self.cron is None) == (self.run_at is None):
            raise ValueError("Give either cron or run_at, not both and not neither.")
        return self

    @model_validator(mode="after")
    def one_workflow(self) -> Self:
        """Reject a routine that names a workflow and also brings its own, or does neither."""
        own = self.name is not None or self.prompt is not None
        if self.workflow_id is not None and own:
            raise ValueError("Give either workflow_id or a name and prompt, not both.")
        if self.workflow_id is None and (self.name is None or self.prompt is None):
            raise ValueError("Give a name and a prompt, or a workflow_id.")
        return self


class RoutineChange(BaseModel):
    """The fields of a routine a person can change. `renew` gives an expiring one 7 more days."""

    cron: Cron | None = None
    enabled: bool | None = None
    labels: dict[str, Any] | None = None
    mode: RoutineMode | None = None
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME_CHARS)
    prompt: str | None = Field(default=None, min_length=1, max_length=MAX_INSTRUCTION_CHARS)
    renew: bool = False
    run_at: datetime | None = None
    timezone: Zone | None = None

    @model_validator(mode="after")
    def one_schedule(self) -> Self:
        """Reject a change that sets both schedules."""
        if self.cron is not None and self.run_at is not None:
            raise ValueError("Give either cron or run_at, not both.")
        return self


class RoutineOut(BaseModel):
    """A routine as the API and the agent's tools show it."""

    created_at: datetime | None
    cron: str | None
    enabled: bool
    expired: bool
    expires_at: datetime | None
    id: int
    labels: dict[str, Any]
    last_run_at: datetime | None
    mode: Mode
    name: str
    next_run_at: datetime | None
    owner: Owner
    prompt: str
    run_at: datetime | None
    timezone: str
    workflow_id: int | None

    @classmethod
    def from_row(cls, row: Routine, now: datetime) -> Self:
        """Return the given routine, with no next run once it has expired."""
        expired = row.expires_at is not None and row.expires_at <= now
        return cls(
            created_at=row.created_at,
            cron=row.cron,
            enabled=row.enabled,
            expired=expired,
            expires_at=row.expires_at,
            id=row.id,
            labels=row.labels,
            last_run_at=row.last_run_at,
            mode=Mode(row.mode),
            name=row.name,
            next_run_at=None if expired else row.next_run_at,
            owner=Owner(row.owner),
            prompt=row.prompt,
            run_at=row.run_at,
            timezone=row.timezone,
            workflow_id=row.workflow_id,
        )


class RoutineLimits(BaseModel, frozen=True):
    """The deployment's rules for routines."""

    agent_floor_minutes: int = Field(default=15, ge=1)
    agent_max: int = Field(default=20, ge=0)
    timezone: str = "UTC"
