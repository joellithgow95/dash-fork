import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import fakeredis
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.function import DeltaToolCall

from dash.agent.policy import ToolPolicy
from dash.agent.tools import thread_tools
from dash.db import Conversation, Store
from dash.inbox.db import InboxStore
from dash.modes import Mode
from dash.nango import Nango
from dash.origin import Origin
from dash.queue import REVIEW, Job, Queue
from dash.threads import Facts, ResolvedBy, State, Status, TaskStatus
from dash.threads.db import TaskStore
from dash.threads.models import render_tasks, state_of
from dash.web import create_app
from dash.worker import Worker
from tests.fakes import (
    Chunk,
    FakeEmbedder,
    FakeExtractor,
    FakeInboxStore,
    FakeStore,
    ScriptedModel,
)
from tests.test_inbox import call, command_tools, tool_returns

NOW = datetime(2026, 11, 11, 12, tzinfo=UTC)
ASK_RUN = ToolPolicy.parse('{"run_command": "ask"}')


def tool(name: str, args: dict[str, Any], call_id: str = "t1") -> dict[int, Any]:
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args), tool_call_id=call_id)}


class Rig:
    def __init__(self, *responses: list[Chunk], policy: ToolPolicy | None = None) -> None:
        self.store = FakeStore()
        self.inbox = FakeInboxStore()
        self.queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
        self.model = ScriptedModel(*responses)
        self.ran: list[str] = []
        tasks = cast("TaskStore", self.store.tasks)
        toolsets = [thread_tools(tasks, cast("Store", self.store)), command_tools(self.ran)]
        self.worker = Worker(
            store=cast("Store", self.store),
            inbox=cast("InboxStore", self.inbox),
            queue=self.queue,
            agent=self.model.engine(toolsets, policy=policy),
            embedder=FakeEmbedder(),
            extractor=FakeExtractor([]),
            top_k=8,
            tasks=tasks,
        )

    async def thread(
        self, origin: Origin = Origin.CHAT, mode: Mode = Mode.FAST_FORWARD
    ) -> uuid.UUID:
        conversation = await self.store.create_conversation(origin=origin, mode=mode)
        await self.store.add_message(conversation.id, "user", "Sort the notes.")
        return conversation.id

    async def turn(self, conversation_id: uuid.UUID, kind: str = "chat") -> None:
        job = Job("1-0", uuid.uuid4().hex, str(conversation_id), kind, {"notice": ""})
        await self.worker.handle(job)

    def conversation(self, conversation_id: uuid.UUID) -> Conversation:
        return self.store.convs[conversation_id]


def conversation(**fields: Any) -> Conversation:
    return Conversation(id=uuid.uuid4(), title="t", status=Status.OPEN.value, **fields)


def test_state_follows_the_record_in_order() -> None:
    read = NOW - timedelta(minutes=5)
    unread = conversation(read_at=read, replied_at=NOW)
    seen = conversation(read_at=NOW, replied_at=read)
    resolved = conversation(read_at=read, replied_at=NOW)
    resolved.status = Status.RESOLVED.value

    assert state_of(unread, Facts(), working=False) == State.UNREAD
    assert state_of(seen, Facts(), working=False) == State.IDLE
    assert state_of(conversation(replied_at=NOW), Facts(), working=False) == State.UNREAD
    assert state_of(unread, Facts(), working=True) == State.WORKING
    assert state_of(unread, Facts(needs=True), working=True) == State.NEEDS_YOU
    assert state_of(resolved, Facts(needs=True), working=True) == State.RESOLVED


async def test_the_agent_plans_and_finishing_every_task_resolves_the_thread() -> None:
    r = Rig(
        [tool("add_tasks", {"titles": ["Read the notes", "File them"]})],
        [tool("update_task", {"id": 1, "status": "done"})],
        [tool("update_task", {"id": 2, "status": "dropped"}, "t2")],
        ["All sorted."],
    )
    thread = await r.thread()

    await r.turn(thread)

    assert [(t.title, t.status) for t in r.store.tasks.rows] == [
        ("Read the notes", "done"),
        ("File them", "dropped"),
    ]
    assert r.conversation(thread).status == Status.RESOLVED
    assert r.conversation(thread).resolved_by == ResolvedBy.TASKS
    assert r.conversation(thread).replied_at is not None


async def test_an_open_task_keeps_the_thread_open() -> None:
    r = Rig([tool("add_tasks", {"titles": ["Read the notes"]})], ["Started."])
    thread = await r.thread()

    await r.turn(thread)

    assert r.conversation(thread).status == Status.OPEN


async def test_a_chat_without_tasks_stays_open_until_the_agent_resolves_it() -> None:
    r = Rig(["Hello."], [tool("resolve_thread", {"note": "Answered the question."})], ["Done."])
    thread = await r.thread()

    await r.turn(thread)
    assert r.conversation(thread).status == Status.OPEN

    await r.store.add_message(thread, "user", "Thanks, that is all.")
    await r.turn(thread)

    assert r.conversation(thread).status == Status.RESOLVED
    assert r.conversation(thread).resolved_by == ResolvedBy.AGENT
    assert r.conversation(thread).resolved_note == "Answered the question."


async def test_resolving_over_an_open_task_is_refused() -> None:
    r = Rig(
        [tool("add_tasks", {"titles": ["Read the notes"]})],
        [tool("resolve_thread", {"note": "Done."}, "t2")],
        ["Not yet."],
    )
    thread = await r.thread()

    await r.turn(thread)

    assert "Refused: these tasks are still open: #1 Read the notes." in tool_returns(
        r.model.requests[-1]
    )
    assert r.conversation(thread).status == Status.OPEN


async def test_a_fixed_task_cannot_be_dropped_and_a_foreign_one_is_refused() -> None:
    r = Rig(
        [tool("update_task", {"id": 1, "status": "dropped"})],
        [tool("update_task", {"id": 2, "status": "done"}, "t2")],
        ["Could not."],
    )
    thread = await r.thread()
    await r.store.tasks.add(thread, ["Send the paper"], fixed=True)
    await r.store.tasks.add(uuid.uuid4(), ["Someone else's"])

    await r.turn(thread)

    returns = tool_returns(r.model.requests[-1])
    assert "Refused: task 1 is fixed and cannot be dropped." in returns
    assert "Refused: this thread has no task 2." in returns
    assert [t.status for t in r.store.tasks.rows] == ["pending", "pending"]


async def test_adding_past_the_cap_is_refused() -> None:
    r = Rig([tool("add_tasks", {"titles": ["One more"]})], ["Full."])
    thread = await r.thread()
    await r.store.tasks.add(thread, [f"Task {n}" for n in range(50)])

    await r.turn(thread)

    assert "Refused: A thread holds at most 50 tasks." in tool_returns(r.model.requests[-1])
    assert len(r.store.tasks.rows) == 50


async def test_a_new_message_reopens_a_resolved_thread() -> None:
    r = Rig([tool("resolve_thread", {"note": "Done."})], ["Done."])
    thread = await r.thread()
    await r.turn(thread)
    assert r.conversation(thread).status == Status.RESOLVED

    await r.store.add_message(thread, "user", "One more thing.")

    assert r.conversation(thread).status == Status.OPEN
    assert r.conversation(thread).resolved_note is None


@pytest.mark.parametrize("origin", [Origin.ROUTINE, Origin.REVIEW, Origin.DREAM])
async def test_a_run_dash_started_resolves_when_it_ends(origin: Origin) -> None:
    r = Rig(["Nothing to report."])
    thread = await r.thread(origin)

    await r.turn(thread, REVIEW)

    assert r.conversation(thread).status == Status.RESOLVED
    assert r.conversation(thread).resolved_by == ResolvedBy.RUN


async def test_a_run_with_an_open_task_stays_open() -> None:
    r = Rig(["Stuck."])
    thread = await r.thread(Origin.ROUTINE)
    await r.store.tasks.add(thread, ["Send the paper"], fixed=True)

    await r.turn(thread, REVIEW)

    assert r.conversation(thread).status == Status.OPEN


async def test_a_turn_that_waits_on_an_approval_never_resolves() -> None:
    r = Rig([call("git push")], policy=ASK_RUN)
    thread = await r.thread(Origin.ROUTINE)

    await r.turn(thread, REVIEW)

    assert r.inbox.rows[0].status == "open"
    assert r.conversation(thread).status == Status.OPEN


async def test_task_tools_run_without_approval_in_manual_mode() -> None:
    r = Rig([tool("add_tasks", {"titles": ["Read the notes"]})], ["Planned."])
    thread = await r.thread(mode=Mode.MANUAL)

    await r.turn(thread)

    assert r.inbox.rows == []
    assert [t.title for t in r.store.tasks.rows] == ["Read the notes"]


async def test_task_tools_are_offered_in_plan_mode_and_the_list_is_in_the_instructions() -> None:
    r = Rig(["Here is the plan."])
    thread = await r.thread(mode=Mode.PLAN)
    await r.store.tasks.add(thread, ["Read the notes"])

    await r.turn(thread)

    offered = {t.name for t in r.model.infos[0].function_tools}
    assert {"add_tasks", "update_task", "resolve_thread"} <= offered
    assert "run_command" not in offered
    instructions = r.model.infos[0].instructions or ""
    assert "This conversation is a thread with an end." in instructions
    assert "- #1 [pending] Read the notes" in instructions


async def test_rendered_tasks_mark_fixed_ones() -> None:
    tasks = FakeStore().tasks
    thread = uuid.uuid4()
    await tasks.add(thread, ["Send the paper"], fixed=True)

    assert render_tasks([]) is None
    assert render_tasks(await tasks.tasks(thread)) == (
        "Tasks in this thread:\n- #1 [pending] Send the paper (fixed)"
    )


async def test_the_sweep_resolves_idle_threads_but_not_ones_that_wait() -> None:
    r = Rig()
    old, waiting, fresh = await r.thread(), await r.thread(), await r.thread()
    for thread in (old, waiting):
        r.conversation(thread).updated_at = NOW - timedelta(days=8)
    r.conversation(fresh).updated_at = NOW - timedelta(days=6)
    r.store.needing.add(waiting)

    await r.worker.sweep(NOW)

    assert r.conversation(old).resolved_by == ResolvedBy.IDLE
    assert r.conversation(waiting).status == Status.OPEN
    assert r.conversation(fresh).status == Status.OPEN


async def test_the_idle_backstop_can_be_turned_off() -> None:
    r = Rig()
    thread = await r.thread()
    r.conversation(thread).updated_at = NOW - timedelta(days=80)
    r.worker.thread_idle_days = 0

    await r.worker.sweep(NOW)

    assert r.conversation(thread).status == Status.OPEN


@pytest.fixture
def fake() -> FakeStore:
    return FakeStore()


@pytest.fixture
def queue() -> Queue:
    return Queue(fakeredis.FakeAsyncRedis(decode_responses=True))


@pytest.fixture
def client(fake: FakeStore, queue: Queue) -> TestClient:
    app = create_app(
        store=cast("Store", fake),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        tasks=cast("TaskStore", fake.tasks),
    )
    return TestClient(app)


def new_thread(client: TestClient) -> str:
    return str(client.post("/api/conversations").json()["id"])


def state(client: TestClient, thread: str) -> str:
    return str(client.get(f"/api/conversations/{thread}").json()["state"])


async def test_a_reply_is_unread_until_the_thread_is_read(
    client: TestClient, fake: FakeStore
) -> None:
    thread = new_thread(client)
    await fake.add_message(uuid.UUID(thread), "assistant", "Here you go.")

    assert state(client, thread) == "unread"
    assert client.post(f"/api/conversations/{thread}/read").status_code == 204
    assert state(client, thread) == "idle"
    assert client.post(f"/api/conversations/{uuid.uuid4()}/read").status_code == 404


def test_a_queued_job_makes_the_thread_working_until_it_is_acked(
    client: TestClient,
) -> None:
    thread = new_thread(client)

    job_id = client.post(f"/api/conversations/{thread}/messages", json={"content": "hi"}).json()[
        "job_id"
    ]

    got = client.get(f"/api/conversations/{thread}").json()
    assert (got["state"], got["job_id"]) == ("working", job_id)
    assert client.get("/api/conversations").json()[0]["state"] == "working"


async def test_an_acked_job_no_longer_counts_as_working(queue: Queue) -> None:
    await queue.ensure_group()
    await queue.enqueue("c1")
    assert list(await queue.unfinished()) == ["c1"]

    job = await queue.claim("w1", block_ms=10)
    assert job is not None
    assert list(await queue.unfinished()) == ["c1"]

    await queue.ack(job)
    assert await queue.unfinished() == {}


def test_an_approval_outranks_a_running_job(client: TestClient, fake: FakeStore) -> None:
    thread = new_thread(client)
    client.post(f"/api/conversations/{thread}/messages", json={"content": "hi"})
    fake.needing.add(uuid.UUID(thread))

    assert state(client, thread) == "needs_you"
    assert client.get(f"/api/conversations/{thread}").json()["job_id"] is None


async def test_tasks_are_listed_and_counted(client: TestClient, fake: FakeStore) -> None:
    thread = new_thread(client)
    [first, _, third] = await fake.tasks.add(uuid.UUID(thread), ["a", "b", "c"])
    await fake.tasks.set_status(uuid.UUID(thread), first.id, TaskStatus.DONE)
    await fake.tasks.set_status(uuid.UUID(thread), third.id, TaskStatus.DROPPED)

    listed = client.get(f"/api/conversations/{thread}/tasks").json()

    assert [(t["title"], t["status"], t["fixed"]) for t in listed] == [
        ("a", "done", False),
        ("b", "pending", False),
        ("c", "dropped", False),
    ]
    assert client.get(f"/api/conversations/{thread}").json()["tasks"] == {"done": 2, "total": 3}
    assert client.get(f"/api/conversations/{uuid.uuid4()}/tasks").status_code == 404


def test_a_person_resolves_and_reopens_a_thread(client: TestClient) -> None:
    thread = new_thread(client)

    resolved = client.post(f"/api/conversations/{thread}/resolve").json()

    assert (resolved["status"], resolved["state"], resolved["resolved_by"]) == (
        "resolved",
        "resolved",
        "user",
    )
    assert resolved["resolved_at"] is not None
    assert [c["id"] for c in client.get("/api/conversations?status=open").json()] == []
    assert [c["id"] for c in client.get("/api/conversations?status=resolved").json()] == [thread]

    reopened = client.post(f"/api/conversations/{thread}/reopen").json()

    assert (reopened["status"], reopened["resolved_by"]) == ("open", None)


def test_resolving_with_an_open_approval_is_409(client: TestClient, fake: FakeStore) -> None:
    thread = new_thread(client)
    fake.needing.add(uuid.UUID(thread))

    assert client.post(f"/api/conversations/{thread}/resolve").status_code == 409
    assert state(client, thread) == "needs_you"


def test_unknown_threads_and_statuses_are_refused(client: TestClient) -> None:
    assert client.post(f"/api/conversations/{uuid.uuid4()}/resolve").status_code == 404
    assert client.post(f"/api/conversations/{uuid.uuid4()}/reopen").status_code == 404
    assert client.get("/api/conversations?status=archived").status_code == 422


def test_writing_to_a_resolved_thread_reopens_it(client: TestClient) -> None:
    thread = new_thread(client)
    client.post(f"/api/conversations/{thread}/resolve")

    sent = client.post(f"/api/conversations/{thread}/messages", json={"content": "again"})

    assert sent.status_code == 202
    assert client.get(f"/api/conversations/{thread}").json()["status"] == "open"
