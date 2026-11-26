import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import fakeredis
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.function import DeltaToolCall

from dash.agent.classifier import Classification, Safety
from dash.agent.policy import SCHEDULE_ROUTINE, ToolPolicy
from dash.agent.tools import inbox_tools, routine_tools
from dash.db import Routine, Store
from dash.inbox.api import create_router
from dash.inbox.db import InboxStore
from dash.modes import Mode
from dash.nango import Nango
from dash.origin import Origin
from dash.queue import JOBS, RESUME, ROUTINE, Job, Queue, RoutineFire
from dash.router import Action, RoutedBy
from dash.routines.db import RoutineStore
from dash.routines.models import RoutineLimits
from dash.threads.db import TaskStore
from dash.web import create_app
from dash.worker import TIMEOUT_MESSAGE, Worker
from dash.workflows.db import WorkflowStore
from tests.fakes import (
    Chunk,
    FakeClassifier,
    FakeEmbedder,
    FakeExtractor,
    FakeInboxStore,
    FakeRoutineStore,
    FakeStore,
    ScriptedModel,
)
from tests.test_inbox import call, command_tools, tool_returns
from tests.test_routines import queued

NOW = datetime(2026, 11, 8, 12, tzinfo=UTC)
ASK_RUN = ToolPolicy.parse('{"run_command": "ask"}')
PROMPT = "Check the build and tell me if it is red."
SAFE = Classification(reason="Only reads.", safety=Safety.SAFE)
SCHEDULE_ARGS = {"name": "Nightly", "prompt": "Groom the backlog.", "cron": "0 3 * * *"}


def tool_call(name: str, args: dict[str, Any], call_id: str = "c9") -> dict[int, Any]:
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args), tool_call_id=call_id)}


@dataclass
class Rig:
    worker: Worker
    store: FakeStore
    inbox: FakeInboxStore
    routines: FakeRoutineStore
    queue: Queue
    model: ScriptedModel
    ran: list[str]
    client: TestClient

    async def add(self, **fields: Any) -> Routine:
        values: dict[str, Any] = {
            "name": "Build",
            "prompt": PROMPT,
            "cron": "0 * * * *",
            "timezone": "UTC",
            "owner": "user",
            "mode": "fast_forward",
            "enabled": True,
            "labels": {},
            "next_run_at": NOW - timedelta(minutes=1),
            **fields,
        }
        return await self.routines.add(Routine(**values))

    async def run(self, routine: Routine, due_at: datetime = NOW) -> Job:
        fire = RoutineFire(due_at=due_at, routine_id=routine.id)
        job = Job(
            "1-0",
            fire.job_id,
            fire.conversation_id,
            ROUTINE,
            {"routine_id": routine.id, "due_at": due_at.isoformat()},
        )
        await self.worker.handle(job)
        return job

    async def resume(self, job: Job, item_ids: list[int], job_id: str = "resume") -> None:
        data = {"item_ids": item_ids}
        await self.worker.handle(Job("2-0", job_id, job.conversation_id, RESUME, data))

    async def events(self, job_id: str) -> list[dict[str, Any]]:
        return [e async for e in self.queue.events(job_id)]

    def messages(self) -> list[tuple[str, str]]:
        return [(i.title, i.body) for i in self.inbox.rows if i.kind == "message"]

    def offered(self, turn: int = -1) -> set[str]:
        return {t.name for t in self.model.infos[turn].function_tools}


async def rig(
    *responses: list[Chunk],
    policy: ToolPolicy | None = None,
    classifier: FakeClassifier | None = None,
    fail: bool = False,
) -> Rig:
    store, inbox = FakeStore(), FakeInboxStore()
    routines = FakeRoutineStore(store, inbox)
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    model = ScriptedModel(*responses, fail=fail)
    ran: list[str] = []
    tools = [
        command_tools(ran),
        inbox_tools(cast("InboxStore", inbox)),
        routine_tools(cast("RoutineStore", routines), RoutineLimits(), lambda: NOW),
    ]
    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=queue,
        agent=model.engine(tools, policy=policy or ToolPolicy.parse(""), classifier=classifier),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        workflows=cast("WorkflowStore", routines.workflows),
        routines=cast("RoutineStore", routines),
        tasks=cast("TaskStore", store.tasks),
    )
    app = create_app(
        store=cast("Store", store),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        routers=[create_router(store=cast("InboxStore", inbox), queue=queue)],
    )
    return Rig(worker, store, inbox, routines, queue, model, ran, TestClient(app))


async def test_a_due_routine_is_claimed_once_by_two_workers() -> None:
    r = await rig()
    routine = await r.add()

    first, second = await asyncio.gather(r.routines.claim_due(NOW), r.routines.claim_due(NOW))

    assert sorted([first, second], key=len) == [[], [RoutineFire(NOW - timedelta(minutes=1), 1)]]
    assert routine.next_run_at == datetime(2026, 11, 8, 13, tzinfo=UTC)


async def test_two_workers_sweeping_at_once_queue_one_job() -> None:
    r = await rig()
    await r.add()
    other = Worker(
        store=cast("Store", r.store),
        inbox=cast("InboxStore", r.inbox),
        queue=r.queue,
        agent=r.model.engine(),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        routines=cast("RoutineStore", r.routines),
    )

    await asyncio.gather(r.worker.fire_routines(NOW), other.fire_routines(NOW))

    assert [(f["kind"], json.loads(f["data"])["routine_id"]) for f in await queued(r.queue)] == [
        (ROUTINE, 1)
    ]


async def test_the_same_fire_enqueued_twice_runs_once() -> None:
    r = await rig()
    fire = RoutineFire(due_at=NOW, routine_id=1)

    first = await r.queue.enqueue_routine(fire)
    second = await r.queue.enqueue_routine(fire)

    assert (first, second) == (fire.job_id, None)
    assert await r.queue.redis.xlen(JOBS) == 1
    assert fire.job_id.isalnum()


async def test_a_second_claim_of_the_same_due_time_is_dropped_by_the_queue() -> None:
    r = await rig()
    routine = await r.add()
    await r.worker.fire_routines(NOW)
    routine.next_run_at, routine.enabled = NOW - timedelta(minutes=1), True

    await r.worker.fire_routines(NOW)

    assert await r.queue.redis.xlen(JOBS) == 1


async def test_fires_for_different_times_or_routines_have_different_ids() -> None:
    fires = [
        RoutineFire(due_at=NOW, routine_id=1),
        RoutineFire(due_at=NOW + timedelta(hours=1), routine_id=1),
        RoutineFire(due_at=NOW, routine_id=2),
    ]

    assert len({f.job_id for f in fires}) == len({f.conversation_id for f in fires}) == 3


async def test_a_missed_run_fires_once_and_the_next_is_computed_from_now() -> None:
    r = await rig()
    routine = await r.add(next_run_at=NOW - timedelta(hours=5))

    fires = await r.routines.claim_due(NOW + timedelta(minutes=10))

    assert [f.due_at for f in fires] == [NOW - timedelta(hours=5)]
    assert routine.next_run_at == datetime(2026, 11, 8, 13, tzinfo=UTC)
    assert await r.routines.claim_due(NOW + timedelta(minutes=10)) == []


async def test_a_one_time_routine_fires_once_even_when_late_and_is_then_disabled() -> None:
    r = await rig()
    routine = await r.add(
        cron=None, run_at=NOW - timedelta(days=3), next_run_at=NOW - timedelta(days=3)
    )

    fires = await r.routines.claim_due(NOW)

    assert len(fires) == 1
    assert (routine.enabled, routine.next_run_at) == (False, None)
    assert await r.routines.claim_due(NOW + timedelta(days=1)) == []


async def test_a_paused_or_expired_routine_does_not_fire() -> None:
    r = await rig()
    await r.add(enabled=False)
    await r.add(owner="agent", expires_at=NOW - timedelta(seconds=1))

    assert await r.routines.claim_due(NOW) == []


async def test_a_fire_starts_a_new_conversation_in_the_routines_mode() -> None:
    r = await rig(["The build is green."])
    routine = await r.add(mode="auto")

    job = await r.run(routine)

    conversation = r.store.convs[uuid.UUID(job.conversation_id)]
    assert (
        conversation.title,
        conversation.mode,
        conversation.origin,
        conversation.routine_id,
    ) == ("Build", "auto", Origin.ROUTINE, routine.id)
    assert [(m.role, m.content) for m in await r.store.messages(conversation.id)] == [
        ("user", PROMPT),
        ("assistant", "The build is green."),
    ]
    assert (await r.events(job.job_id))[-1]["kind"] == "done"
    assert (routine.run_job_id, routine.last_run_at is not None) == (None, True)


async def test_a_fire_is_recorded_on_the_timeline_and_decided_by_the_router() -> None:
    r = await rig(["ok"])
    routine = await r.add()

    job = await r.run(routine)

    [entry] = r.store.timeline_rows
    assert (entry.kind, entry.action, entry.routed_by) == (ROUTINE, Action.ROUTINE, RoutedBy.RULES)
    assert entry.data["routine_id"] == routine.id
    assert entry.data["conversation_id"] == job.conversation_id


async def test_two_runs_are_two_conversations_and_the_second_does_not_see_the_first() -> None:
    r = await rig(["first run"], ["second run"])
    routine = await r.add()

    first = await r.run(routine, NOW)
    second = await r.run(routine, NOW + timedelta(hours=1))

    assert first.conversation_id != second.conversation_id
    assert len(r.store.convs) == 2
    assert [m.content for m in await r.store.messages(uuid.UUID(second.conversation_id))] == [
        PROMPT,
        "second run",
    ]
    assert PROMPT in str(r.model.requests[1])
    assert "first run" not in str(r.model.requests[1])


async def test_a_redelivered_job_does_not_run_again() -> None:
    r = await rig(["once"])
    routine = await r.add()

    job = await r.run(routine)
    await r.worker.handle(job)

    assert len(r.model.requests) == 1
    assert len(r.store.convs) == 1
    assert (await r.events(job.job_id))[-1]["kind"] == "done"


async def test_a_fire_is_skipped_while_the_previous_run_is_going() -> None:
    r = await rig(["never used"])
    routine = await r.add()
    await r.routines.begin_run(routine.id, "earlier-job", datetime.now(UTC))

    job = await r.run(routine, NOW + timedelta(hours=1))

    assert r.store.convs == {}
    assert r.model.requests == []
    assert (await r.events(job.job_id))[-1] == {"kind": "done", "skipped": True}


async def test_a_stale_marker_from_a_dead_worker_does_not_block_forever() -> None:
    r = await rig(["ran"])
    routine = await r.add()
    await r.routines.begin_run(routine.id, "dead-job", datetime.now(UTC) - timedelta(hours=2))

    await r.run(routine)

    assert len(r.store.convs) == 1


async def test_a_run_waiting_on_approval_blocks_the_next_fire_and_resumes_after_an_answer() -> None:
    r = await rig([call("git push")], ["Pushed."], policy=ASK_RUN)
    routine = await r.add()

    job = await r.run(routine)

    [approval] = r.inbox.rows
    assert (approval.kind, approval.data["tool"], approval.conversation_id) == (
        "approval",
        "run_command",
        uuid.UUID(job.conversation_id),
    )
    assert r.ran == []
    assert r.messages() == []
    assert routine.run_job_id is None
    assert await r.routines.is_running(routine.id, NOW)

    skipped = await r.run(routine, NOW + timedelta(hours=1))
    assert (await r.events(skipped.job_id))[-1] == {"kind": "done", "skipped": True}
    assert len(r.store.convs) == 1

    answered = r.client.post(f"/api/inbox/{approval.id}/resolve", json={"decision": "allow"})
    await r.resume(job, [approval.id], answered.json()["job_id"])

    assert r.ran == ["git push"]
    assert tool_returns(r.model.requests[-1]) == ["ran git push"]
    assert r.messages() == []
    assert not await r.routines.is_running(routine.id, NOW)


async def test_an_expired_approval_frees_the_routine_for_its_next_fire() -> None:
    r = await rig([call("git push")], ["Second run."], policy=ASK_RUN)
    routine = await r.add()
    await r.run(routine)

    await r.worker.expire_approvals(datetime.now(UTC) + timedelta(days=2))
    await r.run(routine, NOW + timedelta(hours=1))

    assert len(r.store.convs) == 2


async def test_a_quiet_run_leaves_no_message_and_the_conversation_is_kept() -> None:
    r = await rig(["Nothing to report."])
    routine = await r.add()

    job = await r.run(routine)

    assert r.inbox.rows == []
    assert (await r.store.messages(uuid.UUID(job.conversation_id)))[-1].content == (
        "Nothing to report."
    )


async def test_the_agent_decides_what_to_tell_with_leave_message() -> None:
    note = tool_call("leave_message", {"title": "Build is red", "body": "main fails on lint."})
    r = await rig([note], ["Told them."])
    routine = await r.add()

    job = await r.run(routine)

    [item] = r.inbox.rows
    assert (item.kind, item.title, item.body) == ("message", "Build is red", "main fails on lint.")
    assert item.conversation_id == uuid.UUID(job.conversation_id)
    assert r.messages() == [("Build is red", "main fails on lint.")]


async def test_a_failed_run_leaves_a_message_with_the_error() -> None:
    r = await rig(["partial"], fail=True)
    routine = await r.add()

    job = await r.run(routine)

    assert r.messages() == [("Run failed: Build", "agent: upstream down")]
    assert r.inbox.rows[0].data == {
        "error": "agent: upstream down",
        "workflow_id": routine.workflow_id,
    }
    assert (await r.events(job.job_id))[-1] == {"kind": "error", "message": "agent: upstream down"}
    assert routine.run_job_id is None


async def test_a_failed_run_tells_the_person_without_being_asked() -> None:
    r = await rig(fail=True)
    routine = await r.add()

    await r.run(routine)

    assert len(r.messages()) == 1


async def test_a_deleted_routine_leaves_its_conversation_readable() -> None:
    r = await rig(["ok"])
    routine = await r.add()
    job = await r.run(routine)

    await r.routines.delete(routine.id)

    assert (await r.store.messages(uuid.UUID(job.conversation_id)))[-1].content == "ok"
    assert r.store.convs[uuid.UUID(job.conversation_id)].routine_id is None


async def test_a_fire_of_a_deleted_routine_reports_an_error() -> None:
    r = await rig()
    routine = await r.add()
    await r.routines.delete(routine.id)

    job = await r.run(routine)

    assert (await r.events(job.job_id))[-1] == {
        "kind": "error",
        "message": "That routine does not exist.",
    }


async def test_a_run_is_told_it_is_unattended_and_a_chat_is_not() -> None:
    r = await rig(["a"], ["b"])
    routine = await r.add()
    await r.run(routine)
    conversation = await r.store.create_conversation()
    await r.store.add_message(conversation.id, "user", "hi")

    await r.worker.handle(Job("1-0", "chat", str(conversation.id)))

    assert "leave_message" in (r.model.infos[0].instructions or "")
    assert "scheduled run of a routine" not in (r.model.infos[1].instructions or "")


async def test_the_hint_says_the_reply_is_not_sent() -> None:
    r = await rig(["a"])
    await r.run(await r.add())

    assert "not sent to the person" in (r.model.infos[0].instructions or "")


async def test_a_follow_up_chat_in_a_runs_conversation_is_an_ordinary_chat() -> None:
    r = await rig(["ran"], ["Because lint failed."])
    routine = await r.add()
    run = await r.run(routine)
    conversation_id = uuid.UUID(run.conversation_id)
    await r.store.add_message(conversation_id, "user", "why was it red?")

    await r.worker.handle(Job("3-0", "followup", str(conversation_id)))

    assert "scheduled run of a routine" not in (r.model.infos[1].instructions or "")
    assert SCHEDULE_ROUTINE not in r.offered(1)


async def test_a_follow_up_chat_that_fails_leaves_no_routine_failure_message() -> None:
    r = await rig(fail=True)
    routine = await r.add()
    conversation = await r.store.create_conversation("Build", routine_id=routine.id)
    await r.store.add_message(conversation.id, "user", "why was it red?")

    await r.worker.handle(Job("3-0", "followup", str(conversation.id)))

    assert r.inbox.rows == []


async def test_a_run_is_not_offered_schedule_routine_but_may_list_and_cancel() -> None:
    r = await rig(["a"], ["b"])
    routine = await r.add()
    await r.run(routine)
    conversation = await r.store.create_conversation()
    await r.store.add_message(conversation.id, "user", "hi")
    await r.worker.handle(Job("1-0", "chat", str(conversation.id)))

    assert {"list_routines", "cancel_routine"} <= r.offered(0)
    assert SCHEDULE_ROUTINE not in r.offered(0)
    assert SCHEDULE_ROUTINE in r.offered(1)


async def test_a_run_that_resumes_after_an_approval_still_cannot_create_routines() -> None:
    r = await rig([call("git push")], ["Pushed."], policy=ASK_RUN)
    routine = await r.add()
    job = await r.run(routine)
    approval = r.inbox.rows[0]
    await r.inbox.resolve(approval.id, "allow")

    await r.resume(job, [approval.id])

    assert [SCHEDULE_ROUTINE in r.offered(i) for i in (0, 1)] == [False, False]
    assert "leave_message" in (r.model.infos[1].instructions or "")


async def chat_in(r: Rig, mode: Mode, *responses: list[Chunk]) -> uuid.UUID:
    conversation = await r.store.create_conversation()
    await r.store.set_conversation_mode(conversation.id, mode)
    await r.store.add_message(conversation.id, "user", "schedule it")
    r.model.responses[:0] = responses
    await r.worker.handle(Job("1-0", uuid.uuid4().hex, str(conversation.id)))
    return conversation.id


async def test_the_agent_asks_before_scheduling_with_the_full_prompt() -> None:
    r = await rig()

    conversation_id = await chat_in(
        r, Mode.FAST_FORWARD, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)]
    )

    [approval] = r.inbox.rows
    assert (approval.kind, approval.data["tool"], approval.data["args"]) == (
        "approval",
        SCHEDULE_ROUTINE,
        SCHEDULE_ARGS,
    )
    assert approval.conversation_id == conversation_id
    assert r.routines.rows == {}


async def test_denying_the_schedule_stores_nothing_and_tells_the_agent() -> None:
    r = await rig(["Understood."])
    conversation_id = await chat_in(
        r, Mode.FAST_FORWARD, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)]
    )
    approval = r.inbox.rows[0]
    await r.inbox.resolve(approval.id, "deny")
    job = Job("2-0", "resume", str(conversation_id), RESUME, {"item_ids": [approval.id]})

    await r.worker.handle(job)

    assert r.routines.rows == {}
    assert tool_returns(r.model.requests[-1]) == ["The person denied this call."]


async def test_allowing_the_schedule_creates_an_agent_routine_in_fast_forward() -> None:
    r = await rig(["Scheduled."])
    conversation_id = await chat_in(r, Mode.AUTO, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)])
    approval = r.inbox.rows[0]
    await r.inbox.resolve(approval.id, "allow")

    await r.worker.handle(
        Job("2-0", "resume", str(conversation_id), RESUME, {"item_ids": [approval.id]})
    )

    [routine] = r.routines.rows.values()
    assert (routine.owner, routine.mode, routine.cron, routine.name) == (
        "agent",
        "fast_forward",
        "0 3 * * *",
        "Nightly",
    )


async def test_auto_mode_asks_for_a_schedule_without_asking_the_classifier() -> None:
    classifier = FakeClassifier(SAFE)
    r = await rig(classifier=classifier)

    await chat_in(r, Mode.AUTO, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)])

    assert [i.data["tool"] for i in r.inbox.rows] == [SCHEDULE_ROUTINE]
    assert classifier.asked == []
    assert r.inbox.rows[0].data["audit"]["source"] == "always_ask"


async def test_a_saved_rule_does_not_cover_a_schedule() -> None:
    r = await rig()
    await r.inbox.add_rule(SCHEDULE_ROUTINE)

    await chat_in(r, Mode.FAST_FORWARD, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)])

    assert [i.data["tool"] for i in r.inbox.rows] == [SCHEDULE_ROUTINE]
    assert r.routines.rows == {}


async def test_allow_always_on_a_schedule_saves_no_rule() -> None:
    r = await rig(["Scheduled."])
    conversation_id = await chat_in(
        r, Mode.FAST_FORWARD, [tool_call(SCHEDULE_ROUTINE, SCHEDULE_ARGS)]
    )
    approval = r.inbox.rows[0]

    response = r.client.post(f"/api/inbox/{approval.id}/resolve", json={"decision": "allow_always"})
    await r.worker.handle(
        Job(
            "2-0",
            response.json()["job_id"],
            str(conversation_id),
            RESUME,
            {"item_ids": [approval.id]},
        )
    )

    assert r.inbox.tool_rules == []
    assert len(r.routines.rows) == 1


async def test_a_routine_that_times_out_frees_its_marker_and_tells_the_inbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = await rig()
    routine = await r.add()
    fire = RoutineFire(due_at=NOW, routine_id=routine.id)
    await r.queue.ensure_group()
    await r.queue.enqueue_routine(fire)
    job = await r.queue.claim(r.worker.name, block_ms=10)
    assert job is not None
    r.worker.turn_timeout_seconds = 0.05
    marked_while_running: list[str | None] = []

    async def hang(*args: Any, **kwargs: Any) -> None:
        marked_while_running.append(routine.run_job_id)
        await asyncio.sleep(60)

    monkeypatch.setattr(r.worker, "run_turn", hang)

    await r.worker.process(job)

    assert marked_while_running == [fire.job_id]
    assert routine.run_job_id is None
    assert not await r.routines.is_running(routine.id, NOW)
    assert r.messages() == [("Run failed: Build", TIMEOUT_MESSAGE)]
    assert await r.events(fire.job_id) == [{"kind": "error", "message": TIMEOUT_MESSAGE}]
    assert await r.queue.redis.xlen(JOBS) == 0
