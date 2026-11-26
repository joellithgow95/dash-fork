import asyncio
import uuid
from typing import Any

from dash.db import Workflow
from dash.origin import Origin
from dash.queue import WORKFLOW, Job
from dash.threads import ResolvedBy, Status, TaskStatus
from tests.fakes import make_workflow
from tests.test_inbox import call
from tests.test_routine_worker import ASK_RUN, Rig, rig

STEPS = [
    {"title": "Gather", "detail": "Read the inbox."},
    {"title": "Draft"},
    {"title": "Send", "detail": "Mail it."},
]


async def workflow(r: Rig, **fields: Any) -> Workflow:
    return await r.routines.workflows.add(
        make_workflow(name="Paper", instructions="Make it.", **fields)
    )


async def run(r: Rig, row: Workflow) -> Job:
    """Open the thread as Run now does and handle the job it queues."""
    conversation_id = uuid.uuid4()
    await r.worker.open(row, conversation_id, Origin.WORKFLOW)
    job = Job("1-0", uuid.uuid4().hex, str(conversation_id), WORKFLOW, {"workflow_id": row.id})
    await r.worker.handle(job)
    return job


def steps(r: Rig) -> list[tuple[str, str]]:
    return [(t.title, t.status) for t in r.store.tasks.rows if t.fixed]


def users(r: Rig) -> list[str]:
    return [m.content for m in r.store.msgs if m.role == "user"]


async def test_a_workflow_without_steps_runs_one_turn_and_resolves() -> None:
    r = await rig(["Done."])
    row = await workflow(r)

    job = await run(r, row)

    [conversation] = r.store.convs.values()
    assert (conversation.status, conversation.resolved_by) == (Status.RESOLVED, ResolvedBy.RUN)
    assert len(r.model.requests) == 1
    assert "nobody is watching" in (r.model.infos[0].instructions or "")
    assert (await r.events(job.job_id))[-1]["kind"] == "done"


async def test_three_steps_run_in_order_and_the_thread_resolves() -> None:
    r = await rig(["Gathered."], ["Drafted."], ["Sent."])
    row = await workflow(r, steps=STEPS)

    job = await run(r, row)

    assert users(r) == [
        "Make it.\n\nStep 1 of 3: Gather\n\nRead the inbox.",
        "Step 2 of 3: Draft",
        "Step 3 of 3: Send\n\nMail it.",
    ]
    assert steps(r) == [
        ("Gather", TaskStatus.DONE),
        ("Draft", TaskStatus.DONE),
        ("Send", TaskStatus.DONE),
    ]
    [conversation] = r.store.convs.values()
    assert (conversation.status, conversation.resolved_by) == (Status.RESOLVED, ResolvedBy.RUN)
    events = await r.events(job.job_id)
    assert [e["kind"] for e in events].count("done") == 1
    assert events[-1]["kind"] == "done"


async def test_a_later_step_sees_the_earlier_ones() -> None:
    r = await rig(["Gathered."], ["Drafted."], ["Sent."])

    await run(r, await workflow(r, steps=STEPS))

    last = str(r.model.requests[-1])
    assert "Gathered." in last
    assert "Drafted." in last


async def test_a_step_that_asks_stops_the_walk_until_the_answer() -> None:
    r = await rig(["Gathered."], [call("git push")], ["Pushed."], ["Sent."], policy=ASK_RUN)
    row = await workflow(r, steps=STEPS)

    job = await run(r, row)

    assert steps(r) == [
        ("Gather", TaskStatus.DONE),
        ("Draft", TaskStatus.IN_PROGRESS),
        ("Send", TaskStatus.PENDING),
    ]
    [conversation] = r.store.convs.values()
    assert conversation.status == Status.OPEN
    [approval] = r.inbox.rows
    ended = (await r.events(job.job_id))[-1]
    assert (ended["kind"], ended["awaiting"]) == ("done", [approval.id])

    answered = r.client.post(f"/api/inbox/{approval.id}/resolve", json={"decision": "allow"})
    await r.resume(job, [approval.id], answered.json()["job_id"])

    assert r.ran == ["git push"]
    assert steps(r) == [
        ("Gather", TaskStatus.DONE),
        ("Draft", TaskStatus.DONE),
        ("Send", TaskStatus.DONE),
    ]
    assert conversation.status == Status.RESOLVED
    assert r.messages() == []
    resumed = await r.events(answered.json()["job_id"])
    assert [e["kind"] for e in resumed].count("done") == 1


async def test_a_step_that_fails_stops_the_walk_and_tells_the_inbox() -> None:
    r = await rig(["Gathered."], ["Half"], fail=True)
    row = await workflow(r, steps=STEPS)

    await run(r, row)

    assert steps(r)[0] == ("Gather", TaskStatus.IN_PROGRESS)
    assert len(r.model.requests) == 1
    [conversation] = r.store.convs.values()
    assert conversation.status == Status.OPEN
    assert r.messages() == [("Run failed: Paper", "agent: upstream down")]


async def test_each_step_moves_the_deadline_to_a_full_timeout_from_its_start() -> None:
    r = await rig(["Gathered."], ["Drafted."], ["Sent."])
    r.worker.turn_timeout_seconds = 30
    async with asyncio.timeout(30) as deadline:
        first = deadline.when()
        r.worker.deadline = deadline
        await run(r, await workflow(r, steps=STEPS))
        moved = deadline.when()

    assert first is not None
    assert moved is not None
    assert moved > first


async def test_a_run_is_not_offered_the_tools_that_write_future_work() -> None:
    r = await rig(["Done."])

    await run(r, await workflow(r))

    assert "schedule_routine" not in r.offered()
    assert "list_routines" in r.offered()


async def test_a_deleted_workflow_is_an_error_not_a_crash() -> None:
    r = await rig()
    job = Job("1-0", "j", str(uuid.uuid4()), WORKFLOW, {"workflow_id": 99})

    await r.worker.handle(job)

    assert (await r.events("j"))[-1] == {
        "kind": "error",
        "message": "That workflow does not exist.",
    }
