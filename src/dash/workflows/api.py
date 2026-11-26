"""The routes that list, create, change, delete and run workflows, and switch their triggers."""

import uuid
from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from dash.catalog import Catalog
from dash.db import Store, Workflow
from dash.model_catalog import ModelCatalog
from dash.origin import Origin
from dash.queue import Queue
from dash.routines import utcnow
from dash.routines.db import RoutineStore
from dash.routines.models import RoutineChange
from dash.routines.service import RoutineRefusedError, change_routine
from dash.threads.db import TaskStore
from dash.workflows import Owner, TriggerKind
from dash.workflows.db import WorkflowStore
from dash.workflows.models import (
    NewWorkflow,
    TriggerChange,
    TriggerOut,
    WorkflowChange,
    WorkflowOut,
    settings_refusal,
    workflow_values,
)
from dash.workflows.run import first_message, open_run

NO_WORKFLOW = "No such workflow."
BUILTIN_DELETE = "A built-in workflow can be changed but not deleted."
BUILTIN_STEPS = "A built-in workflow runs as one turn, so it cannot have steps."


class RunStarted(BaseModel):
    """The job and the thread a run-now request started."""

    conversation_id: uuid.UUID
    job_id: str


def create_router(
    *,
    workflows: WorkflowStore,
    routines: RoutineStore,
    store: Store,
    queue: Queue,
    tasks: TaskStore | None,
    catalog: Catalog,
    models: ModelCatalog,
    clock: Callable[[], datetime] = utcnow,
) -> APIRouter:
    """Return the workflow routes."""
    router = APIRouter(prefix="/api/workflows", tags=["workflows"])
    model_ids = {choice.id for choice in models.choices}

    async def found(workflow_id: int) -> Workflow:
        row = await workflows.get(workflow_id)
        if row is None:
            raise HTTPException(404, NO_WORKFLOW)
        return row

    async def described(row: Workflow) -> WorkflowOut:
        last = (await workflows.last_runs()).get(row.id)
        return WorkflowOut.from_row(row, await workflows.triggers(row.id), last)

    @router.get("")
    async def listing() -> list[WorkflowOut]:
        """List the workflows with their triggers and when each last ran."""
        rows, triggers, last = (
            await workflows.workflows(),
            await workflows.triggers(),
            await workflows.last_runs(),
        )
        return [
            WorkflowOut.from_row(
                row, [t for t in triggers if t.workflow_id == row.id], last.get(row.id)
            )
            for row in rows
        ]

    @router.get("/{workflow_id}")
    async def one(workflow_id: int) -> WorkflowOut:
        """Return one workflow with its triggers."""
        return await described(await found(workflow_id))

    @router.post("", status_code=201)
    async def add(body: NewWorkflow) -> WorkflowOut:
        """Create a workflow owned by the person."""
        refused = settings_refusal(body.model, body.mounts, model_ids, catalog, body.steps)
        if refused:
            raise HTTPException(422, refused)
        row = await workflows.add(Workflow(**workflow_values(body), owner=Owner.USER.value))
        return await described(row)

    @router.patch("/{workflow_id}")
    async def change(workflow_id: int, body: WorkflowChange) -> WorkflowOut:
        """Change the given fields of a workflow."""
        current = await found(workflow_id)
        refused = settings_refusal(
            body.model, body.mounts or [], model_ids, catalog, body.steps or []
        ) or (BUILTIN_STEPS if current.builtin and body.steps else None)
        if refused:
            raise HTTPException(422, refused)
        row = await workflows.update(workflow_id, **workflow_values(body))
        if row is None:
            raise HTTPException(404, NO_WORKFLOW)
        return await described(row)

    @router.delete("/{workflow_id}", status_code=204)
    async def remove(workflow_id: int) -> None:
        """Delete a workflow and its triggers, keeping the conversations it started."""
        if (await found(workflow_id)).builtin:
            raise HTTPException(409, BUILTIN_DELETE)
        await workflows.delete(workflow_id)

    @router.patch("/{workflow_id}/triggers/{trigger_id}")
    async def toggle(workflow_id: int, trigger_id: int, body: TriggerChange) -> TriggerOut:
        """Turn one of the workflow's triggers on or off."""
        trigger = next(
            (t for t in await workflows.triggers(workflow_id) if t.id == trigger_id), None
        )
        if trigger is None:
            raise HTTPException(404, "No such trigger on this workflow.")
        if trigger.kind == TriggerKind.SCHEDULE:
            # A schedule turned back on needs its next run worked out, as for a routine.
            try:
                await change_routine(
                    routines, trigger_id, RoutineChange(enabled=body.enabled), clock()
                )
            except RoutineRefusedError as ex:
                raise HTTPException(422, str(ex)) from ex
        else:
            await workflows.set_trigger_enabled(trigger_id, body.enabled)
        changed = next(t for t in await workflows.triggers(workflow_id) if t.id == trigger_id)
        return TriggerOut.from_row(changed)

    @router.post("/{workflow_id}/run", status_code=202)
    async def run(workflow_id: int) -> RunStarted:
        """Start a run of the workflow now, in a new thread."""
        row = await found(workflow_id)
        if row.builtin:
            raise HTTPException(409, "A built-in workflow is started by its event, not by hand.")
        conversation_id = uuid.uuid4()
        await open_run(
            store,
            tasks,
            row,
            conversation_id=conversation_id,
            origin=Origin.WORKFLOW,
            message=first_message(row),
            models=model_ids,
            catalog=catalog,
        )
        job_id = await queue.enqueue_workflow(row.id, str(conversation_id))
        return RunStarted(conversation_id=conversation_id, job_id=job_id)

    return router
