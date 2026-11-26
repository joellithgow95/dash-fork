"""How a workflow becomes a run: the thread it opens, its first message, and what turns are told."""

import shlex
import uuid
from collections.abc import Collection
from pathlib import PurePosixPath

from dash.catalog import HUBS_DIR, Catalog, Selection
from dash.db import Conversation, Store, Workflow
from dash.modes import Mode
from dash.origin import Origin
from dash.threads.db import TaskStore
from dash.workflows import (
    RUN_HINT,
    SCRIPT_OUTPUT_CHARS,
    SCRIPT_RUNNERS,
    STEPS_HINT,
    StepKind,
)
from dash.workflows.models import Step, script_hubs


def steps_of(workflow: Workflow) -> list[Step]:
    """Return the workflow's steps."""
    return [Step.model_validate(step) for step in workflow.steps]


def step_prompt(number: int, total: int, step: Step) -> str:
    """Return the message that starts one step of a run."""
    head = f"Step {number} of {total}: {step.title}"
    return f"{head}\n\n{step.detail}" if step.detail else head


def first_message(workflow: Workflow) -> str:
    """Return a run's first message: the instructions, and the first step if a turn does it."""
    steps = steps_of(workflow)
    if not steps or steps[0].kind == StepKind.SCRIPT:
        return workflow.instructions
    return f"{workflow.instructions}\n\n{step_prompt(1, len(steps), steps[0])}"


def script_command(step: Step) -> str:
    """Return the shell that runs a script step's file as it was at its commit, then removes it.

    The run's clone of the hub only holds published commits, so an unpublished one fails here.
    """
    path, commit = step.path or "", step.commit or ""
    suffix = PurePosixPath(path).suffix
    copy = f".dash-script-{uuid.uuid4().hex[:8]}{suffix}"
    hub = shlex.quote(f"{HUBS_DIR}/{step.hub}")
    return (
        f"git -C {hub} show {shlex.quote(f'{commit}:{path}')} > {copy} && "
        f"{SCRIPT_RUNNERS[suffix]} {copy}; code=$?; rm -f {copy}; exit $code"
    )


def script_report(step: Step, exit_code: int | None, output: str) -> str:
    """Return what the thread and the run's history keep of a script step's run."""
    tail = output[-SCRIPT_OUTPUT_CHARS:].strip()
    ended = "did not finish" if exit_code is None else f"exited {exit_code}"
    head = f"Ran `{step.path}` from hub {step.hub} at {(step.commit or '')[:7]}: {ended}."
    return f"{head}\n\n```\n{tail}\n```" if tail else head


def run_hint(workflow: Workflow) -> str:
    """Return what every turn of an unattended run is told: that nobody watches, and its steps."""
    parts = [RUN_HINT]
    if workflow.steps:
        parts.append(STEPS_HINT)
    return "\n\n".join(parts)


async def open_run(
    store: Store,
    tasks: TaskStore | None,
    workflow: Workflow,
    *,
    conversation_id: uuid.UUID,
    origin: Origin,
    message: str,
    models: Collection[str],
    catalog: Catalog,
    title: str | None = None,
    trigger_id: int | None = None,
) -> Conversation:
    """Open the thread a run of the workflow works in: its settings, first message and steps.

    The thread is titled with the workflow's name unless a title is given. A model the catalog no
    longer holds falls back to the default, and a mount it no longer holds is left out.
    """
    conversation = await store.create_conversation(
        title or workflow.name,
        conversation_id=conversation_id,
        mode=Mode(workflow.mode),
        model=workflow.model if workflow.model in models else None,
        origin=origin,
        workflow_id=workflow.id,
        routine_id=trigger_id,
    )
    steps = steps_of(workflow)
    selections = [Selection.model_validate(m) for m in workflow.mounts]
    mounted = {(s.kind, s.name) for s in selections}
    selections += [s for s in script_hubs(steps) if (s.kind, s.name) not in mounted]
    held = [(s.kind, s.name, s.mode) for s in selections if catalog.holds(s)]
    if held:
        await store.set_workspace_mounts(conversation_id, held)
    await store.add_message(conversation_id, "user", message)
    if steps and tasks is not None:
        await tasks.add(conversation_id, [step.title for step in steps], fixed=True)
    return conversation
