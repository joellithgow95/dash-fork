"""Decides what an inbound job is for before the worker acts on it."""

from collections.abc import Callable
from enum import StrEnum

from pydantic import BaseModel, Field

from dash.queue import (
    ARTIFACT_WRITE,
    CHAT,
    DREAM,
    RESUME,
    REVIEW,
    ROUTINE,
    UPDATE,
    WORKFLOW,
    Job,
)


class Action(StrEnum):
    """What the worker does with a job."""

    ARTIFACT_WRITE = "artifact_write"
    CHAT = "chat"
    DREAM = "dream"
    FLAG = "flag"
    IGNORE = "ignore"
    REMEMBER = "remember"
    RESUME = "resume"
    REVIEW = "review"
    ROUTINE = "routine"
    WORKFLOW = "workflow"


class RoutedBy(StrEnum):
    """The stage that made a decision."""

    FALLBACK = "fallback"
    MODEL = "model"
    RULES = "rules"


class Decision(BaseModel):
    """What to do with a job, which stage decided, and why."""

    action: Action
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str = Field(max_length=200)
    routed_by: RoutedBy


Stage = Callable[[Job, Action | None], Decision | None]

KIND_ACTIONS: dict[str, Action] = {
    ARTIFACT_WRITE: Action.ARTIFACT_WRITE,
    CHAT: Action.CHAT,
    DREAM: Action.DREAM,
    RESUME: Action.RESUME,
    REVIEW: Action.REVIEW,
    ROUTINE: Action.ROUTINE,
    WORKFLOW: Action.WORKFLOW,
}


def rules(job: Job, source_route: Action | None) -> Decision | None:
    """Return the fixed decision for a job kind with one action, or for a source with a route."""
    kind_action = KIND_ACTIONS.get(job.kind)
    if kind_action is not None:
        return Decision(
            action=kind_action,
            reason=f"A {job.kind} job is always handled as {kind_action}.",
            routed_by=RoutedBy.RULES,
        )
    if job.kind == UPDATE and source_route is not None:
        return Decision(
            action=source_route,
            reason=f"The source's route is {source_route}.",
            routed_by=RoutedBy.RULES,
        )
    return None


def fallback(job: Job, source_route: Action | None) -> Decision:
    """Return the decision that keeps today's behaviour: remember updates, chat for the rest."""
    if job.kind == UPDATE:
        return Decision(
            action=Action.REMEMBER, reason="No rule applied.", routed_by=RoutedBy.FALLBACK
        )
    return Decision(
        action=Action.CHAT, reason=f"Unknown job kind {job.kind!r}.", routed_by=RoutedBy.FALLBACK
    )


STAGES: tuple[Stage, ...] = (rules,)


def route(job: Job, source_route: Action | None) -> Decision:
    """Return the first stage's decision for the job, or the fallback."""
    return next(
        (d for d in (stage(job, source_route) for stage in STAGES) if d is not None),
        fallback(job, source_route),
    )
