"""What clients send to make or change a workflow, and what they get back."""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, Field, model_validator

from dash.catalog import Catalog, Selection
from dash.db import Trigger, Workflow
from dash.model_catalog import DEFAULT_MODEL
from dash.modes import DEFAULT_MODE, Mode
from dash.routines.models import RoutineMode
from dash.workflows import (
    COMMIT,
    MAX_DETAIL_CHARS,
    MAX_INSTRUCTION_CHARS,
    MAX_NAME_CHARS,
    MAX_STEP_TITLE_CHARS,
    MAX_STEPS,
    SCRIPT_PATH,
    Owner,
    StepKind,
    TriggerKind,
)


class Step(BaseModel):
    """One fixed step of a workflow: a turn on its title and detail, or a script from a hub.

    A script step names the hub, the file's path in it and the commit to run it at.
    """

    commit: str | None = Field(default=None, pattern=COMMIT)
    detail: str = Field(default="", max_length=MAX_DETAIL_CHARS)
    hub: str | None = None
    kind: StepKind = StepKind.AGENT
    path: str | None = Field(default=None, pattern=SCRIPT_PATH)
    title: str = Field(min_length=1, max_length=MAX_STEP_TITLE_CHARS)

    @model_validator(mode="after")
    def script_fields(self) -> Self:
        """Require a hub, path and commit on a script step, and none on an agent step."""
        named = [self.hub, self.path, self.commit]
        if self.kind == StepKind.SCRIPT and None in named:
            raise ValueError("A script step needs a hub, a path and a commit.")
        if self.kind == StepKind.AGENT and any(value is not None for value in named):
            raise ValueError("Only a script step has a hub, a path and a commit.")
        return self


class NewWorkflow(BaseModel):
    """A workflow to create. `model` is a model catalog id, or `default` for the default model."""

    instructions: str = Field(min_length=1, max_length=MAX_INSTRUCTION_CHARS)
    labels: dict[str, Any] = Field(default_factory=dict[str, Any])
    mode: RoutineMode = DEFAULT_MODE
    model: str | None = None
    mounts: list[Selection] = Field(default_factory=list[Selection])
    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS)
    steps: list[Step] = Field(default_factory=list[Step], max_length=MAX_STEPS)


class WorkflowChange(BaseModel):
    """The fields of a workflow to change. Fields left out keep their value."""

    instructions: str | None = Field(default=None, min_length=1, max_length=MAX_INSTRUCTION_CHARS)
    labels: dict[str, Any] | None = None
    mode: RoutineMode | None = None
    model: str | None = None
    mounts: list[Selection] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME_CHARS)
    steps: list[Step] | None = Field(default=None, max_length=MAX_STEPS)


class TriggerChange(BaseModel):
    """Turn a trigger on or off."""

    enabled: bool


class TriggerOut(BaseModel):
    """A trigger as the API shows it with its workflow."""

    cron: str | None
    enabled: bool
    expires_at: datetime | None
    id: int
    kind: TriggerKind
    next_run_at: datetime | None
    owner: Owner
    run_at: datetime | None
    timezone: str

    @classmethod
    def from_row(cls, row: Trigger) -> Self:
        """Return the given trigger."""
        return cls(
            cron=row.cron,
            enabled=row.enabled,
            expires_at=row.expires_at,
            id=row.id,
            kind=TriggerKind(row.kind),
            next_run_at=row.next_run_at,
            owner=Owner(row.owner),
            run_at=row.run_at,
            timezone=row.timezone,
        )


class WorkflowOut(BaseModel):
    """A workflow as the API and the agent's tools show it, with its triggers and its last run."""

    builtin: str | None
    created_at: datetime | None
    id: int
    instructions: str
    labels: dict[str, Any]
    last_run_at: datetime | None
    mode: Mode
    model: str | None
    mounts: list[Selection]
    name: str
    owner: Owner
    steps: list[Step]
    triggers: list[TriggerOut]
    updated_at: datetime | None

    @classmethod
    def from_row(
        cls, row: Workflow, triggers: Sequence[Trigger] = (), last_run_at: datetime | None = None
    ) -> Self:
        """Return the given workflow with the given triggers."""
        return cls(
            builtin=row.builtin,
            created_at=row.created_at,
            id=row.id,
            instructions=row.instructions,
            labels=row.labels,
            last_run_at=last_run_at,
            mode=Mode(row.mode),
            model=row.model,
            mounts=[Selection.model_validate(m) for m in row.mounts],
            name=row.name,
            owner=Owner(row.owner),
            steps=[Step.model_validate(s) for s in row.steps],
            triggers=[TriggerOut.from_row(t) for t in triggers],
            updated_at=row.updated_at,
        )


def stored_model(model: str | None) -> str | None:
    """Return the model as a workflow stores it: None for the default."""
    return None if model in (None, DEFAULT_MODEL) else model


def script_hubs(steps: Sequence[Step]) -> list[Selection]:
    """Return the hubs the workflow's script steps run from, read-only, each once."""
    names = dict.fromkeys(s.hub for s in steps if s.kind == StepKind.SCRIPT and s.hub)
    return [Selection(kind="hub", name=name) for name in names]


def settings_refusal(
    model: str | None,
    mounts: Sequence[Selection],
    models: Collection[str],
    catalog: Catalog,
    steps: Sequence[Step] = (),
) -> str | None:
    """Return why a workflow's model, mounts or script hubs can't be used, or None if they can."""
    chosen = stored_model(model)
    if chosen is not None and chosen not in models:
        return f"No such model: {chosen}."
    unknown = [m.name for m in [*mounts, *script_hubs(steps)] if not catalog.holds(m)]
    if unknown:
        return f"Not in the catalog: {', '.join(dict.fromkeys(unknown))}."
    return None


def workflow_values(spec: NewWorkflow | WorkflowChange) -> dict[str, Any]:
    """Return the columns a new workflow has, or the ones a change sets.

    In a change a field left out or null keeps its value, except `model`, where null means the
    default model.
    """
    if isinstance(spec, NewWorkflow):
        values = spec.model_dump(mode="json")
    else:
        values = {
            key: value
            for key, value in spec.model_dump(mode="json", exclude_unset=True).items()
            if value is not None or key == "model"
        }
    if "model" in values:
        values["model"] = stored_model(values["model"])
    return values
