from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dash.queue import Queue, RoutineFire
from dash.routines import utcnow
from dash.routines.builtin import Builtin, BuiltinId, BuiltinSpec, describe
from dash.routines.db import RoutineStore
from dash.routines.models import NewRoutine, RoutineChange, RoutineLimits, RoutineOut
from dash.routines.service import RoutineRefusedError, change_routine, create_routine
from dash.workflows import Owner

MAX_ROUTINE_ID = 2**63 - 1
BUILTIN_REFUSAL = "Kubernetes schedules this job, so it cannot be changed, run or deleted here."
ALREADY_RUNNING = "The routine's previous run is still going."


class RoutineList(BaseModel):
    """The routines people and the agent made, and the built-in jobs."""

    builtin: list[Builtin]
    routines: list[RoutineOut]


class RunStarted(BaseModel):
    """The job a run-now request queued."""

    job_id: str


def stored_id(routine_id: str) -> int:
    """Return the id of a stored routine, refusing a built-in's name and anything not a number."""
    if routine_id in set(BuiltinId):
        raise HTTPException(409, BUILTIN_REFUSAL)
    if not routine_id.isascii() or not routine_id.isdigit() or int(routine_id) > MAX_ROUTINE_ID:
        raise HTTPException(404, "No such routine.")
    return int(routine_id)


RoutineId = Annotated[int, Depends(stored_id)]


def create_router(
    *,
    store: RoutineStore,
    queue: Queue,
    limits: RoutineLimits,
    builtins: Sequence[BuiltinSpec],
    clock: Callable[[], datetime] = utcnow,
) -> APIRouter:
    """Return the routes that list, create, change, delete and run routines."""
    router = APIRouter(prefix="/api/routines", tags=["routines"])

    @router.get("")
    async def routines() -> RoutineList:
        """List the routines and the built-in jobs."""
        now = clock()
        return RoutineList(
            builtin=[describe(s, await store.last_job_at(s.timeline_kind), now) for s in builtins],
            routines=[RoutineOut.from_row(row, now) for row in await store.routines()],
        )

    @router.post("", status_code=201)
    async def add(body: NewRoutine) -> RoutineOut:
        """Create a routine owned by the person."""
        now = clock()
        try:
            row = await create_routine(store, body, Owner.USER, limits, now)
        except RoutineRefusedError as ex:
            raise HTTPException(422, str(ex)) from ex
        return RoutineOut.from_row(row, now)

    @router.patch("/{routine_id}")
    async def change(routine_id: RoutineId, body: RoutineChange) -> RoutineOut:
        """Change, pause, resume or renew a routine."""
        now = clock()
        try:
            row = await change_routine(store, routine_id, body, now)
        except RoutineRefusedError as ex:
            raise HTTPException(422, str(ex)) from ex
        if row is None:
            raise HTTPException(404, "No such routine.")
        return RoutineOut.from_row(row, now)

    @router.delete("/{routine_id}", status_code=204)
    async def remove(routine_id: RoutineId) -> None:
        """Delete a routine and keep the conversations it started."""
        if not await store.delete(routine_id):
            raise HTTPException(404, "No such routine.")

    @router.post("/{routine_id}/run", status_code=202)
    async def run(routine_id: RoutineId) -> RunStarted:
        """Queue a run of a routine now, leaving its schedule alone."""
        now = clock()
        if await store.get(routine_id) is None:
            raise HTTPException(404, "No such routine.")
        if await store.is_running(routine_id, now):
            raise HTTPException(409, ALREADY_RUNNING)
        job_id = await queue.enqueue_routine(RoutineFire(due_at=now, routine_id=routine_id))
        if job_id is None:
            raise HTTPException(409, ALREADY_RUNNING)
        return RunStarted(job_id=job_id)

    return router
