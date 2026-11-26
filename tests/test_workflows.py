import asyncio
import uuid
from typing import Any, cast

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash.agent.policy import ALWAYS_ASK_TOOLS, RUN_WITHHELD, SAVE_WORKFLOW, UNSAVEABLE_TOOLS
from dash.agent.tools import workflow_tools
from dash.catalog import Catalog, Hub, Selection
from dash.db import Routine, Store
from dash.model_catalog import ModelCatalog, ModelChoice
from dash.origin import Origin
from dash.queue import WORKFLOW, Queue
from dash.routines.db import RoutineStore
from dash.threads.db import TaskStore
from dash.workflows import PR_REVIEW, RUN_HINT, STEPS_HINT
from dash.workflows.api import BUILTIN_DELETE, BUILTIN_STEPS, create_router
from dash.workflows.db import WorkflowStore
from dash.workflows.run import first_message, open_run, run_hint
from tests.fakes import FakeRoutineStore, FakeStore, FakeWorkflowStore, make_workflow
from tests.test_routines import NOW, Clock, queued, tool
from tests.test_webhook import client_for, deliver, pull_request

CATALOG = Catalog(hubs=[Hub(name="notes")])
MODELS = ModelCatalog(
    choices=[ModelChoice(id="local", model="qwen", base_url="http://models.invalid/v1")]
)
STEPS = [{"title": "Gather", "detail": "Read the inbox."}, {"title": "Write"}]


class Setup:
    def __init__(self) -> None:
        self.store = FakeStore()
        self.routines = FakeRoutineStore(self.store)
        self.workflows = self.routines.workflows
        self.queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
        app = FastAPI()
        app.include_router(
            create_router(
                workflows=cast("WorkflowStore", self.workflows),
                routines=cast("RoutineStore", self.routines),
                store=cast("Store", self.store),
                queue=self.queue,
                tasks=cast("TaskStore", self.store.tasks),
                catalog=CATALOG,
                models=MODELS,
                clock=Clock(),
            )
        )
        self.client = TestClient(app)

    def create(self, **fields: Any) -> dict[str, Any]:
        made = self.client.post(
            "/api/workflows", json={"name": "Digest", "instructions": "Sum up.", **fields}
        )
        assert made.status_code == 201, made.text
        return made.json()


@pytest.fixture
def api() -> Setup:
    return Setup()


def test_a_workflow_with_no_steps_gets_the_defaults(api: Setup) -> None:
    made = api.create()

    assert {k: made[k] for k in ("steps", "mode", "model", "mounts", "owner", "triggers")} == {
        "steps": [],
        "mode": "fast_forward",
        "model": None,
        "mounts": [],
        "owner": "user",
        "triggers": [],
    }
    assert api.client.get("/api/workflows").json() == [made]


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"model": "gpt-9"}, "No such model: gpt-9."),
        ({"mounts": [{"kind": "hub", "name": "secret"}]}, "Not in the catalog: secret."),
    ],
)
def test_a_model_or_mount_the_catalogs_lack_is_refused(
    api: Setup, fields: dict[str, Any], reason: str
) -> None:
    refused = api.client.post(
        "/api/workflows", json={"name": "Digest", "instructions": "Sum up.", **fields}
    )

    assert (refused.status_code, refused.json()["detail"]) == (422, reason)
    assert api.workflows.rows == {}


def test_more_than_twenty_steps_are_refused(api: Setup) -> None:
    steps = [{"title": f"Step {n}"} for n in range(21)]

    refused = api.client.post(
        "/api/workflows", json={"name": "Digest", "instructions": "Sum up.", "steps": steps}
    )

    assert refused.status_code == 422


def test_a_patch_changes_only_what_it_names(api: Setup) -> None:
    made = api.create(model="local", steps=STEPS)

    changed = api.client.patch(
        f"/api/workflows/{made['id']}", json={"instructions": "Sum up less."}
    )

    assert changed.status_code == 200
    assert changed.json() == {
        **made,
        "instructions": "Sum up less.",
        "updated_at": changed.json()["updated_at"],
    }


def test_the_default_model_is_stored_as_none(api: Setup) -> None:
    made = api.create(model="local")

    changed = api.client.patch(f"/api/workflows/{made['id']}", json={"model": "default"})

    assert changed.json()["model"] is None


def test_an_unknown_workflow_is_404(api: Setup) -> None:
    assert api.client.get("/api/workflows/9").status_code == 404
    assert api.client.patch("/api/workflows/9", json={"name": "x"}).status_code == 404
    assert api.client.delete("/api/workflows/9").status_code == 404
    assert api.client.post("/api/workflows/9/run").status_code == 404


def test_the_built_in_review_workflow_is_kept_and_takes_no_steps(api: Setup) -> None:
    workflow, _ = api.workflows.seed_review()

    deleted = api.client.delete(f"/api/workflows/{workflow.id}")
    stepped = api.client.patch(f"/api/workflows/{workflow.id}", json={"steps": STEPS})

    assert (deleted.status_code, deleted.json()["detail"]) == (409, BUILTIN_DELETE)
    assert (stepped.status_code, stepped.json()["detail"]) == (422, BUILTIN_STEPS)
    assert [r["builtin"] for r in api.client.get("/api/workflows").json()] == [PR_REVIEW]


def test_deleting_a_workflow_deletes_its_triggers_and_keeps_its_runs(api: Setup) -> None:
    made = api.create()
    run = api.client.post(f"/api/workflows/{made['id']}/run").json()
    asyncio.run(api.routines.add(routine_for(made["id"])))

    assert api.client.delete(f"/api/workflows/{made['id']}").status_code == 204

    assert api.routines.rows == {}
    conversation = api.store.convs[uuid.UUID(run["conversation_id"])]
    assert conversation.workflow_id is None


def test_a_workflow_lists_its_schedules_and_events(api: Setup) -> None:
    made = api.create()
    asyncio.run(api.routines.add(routine_for(made["id"], cron="0 7 * * *")))
    asyncio.run(api.routines.add(routine_for(made["id"], cron="0 18 * * *")))

    listed = api.client.get(f"/api/workflows/{made['id']}").json()

    assert [(t["kind"], t["cron"]) for t in listed["triggers"]] == [
        ("schedule", "0 7 * * *"),
        ("schedule", "0 18 * * *"),
    ]


def test_a_trigger_is_switched_off_and_on(api: Setup) -> None:
    workflow, trigger = api.workflows.seed_review()
    made = api.create()
    routine = asyncio.run(api.routines.add(routine_for(made["id"])))

    off = api.client.patch(
        f"/api/workflows/{workflow.id}/triggers/{trigger.id}", json={"enabled": False}
    )
    paused = api.client.patch(
        f"/api/workflows/{made['id']}/triggers/{routine.id}", json={"enabled": False}
    )
    elsewhere = api.client.patch(
        f"/api/workflows/{made['id']}/triggers/{trigger.id}", json={"enabled": False}
    )

    assert (off.status_code, off.json()["enabled"]) == (200, False)
    assert (paused.json()["enabled"], routine.next_run_at) == (False, None)
    assert elsewhere.status_code == 404
    resumed = api.client.patch(
        f"/api/workflows/{made['id']}/triggers/{routine.id}", json={"enabled": True}
    )
    assert resumed.json()["next_run_at"] is not None


async def test_run_now_opens_the_thread_and_queues_a_workflow_job(api: Setup) -> None:
    made = api.create(steps=STEPS, model="local", mounts=[{"kind": "hub", "name": "notes"}])

    started = api.client.post(f"/api/workflows/{made['id']}/run")

    assert started.status_code == 202
    conversation_id = uuid.UUID(started.json()["conversation_id"])
    conversation = api.store.convs[conversation_id]
    assert (conversation.origin, conversation.workflow_id, conversation.routine_id) == (
        Origin.WORKFLOW,
        made["id"],
        None,
    )
    assert conversation.model == "local"
    assert [(t.title, t.fixed) for t in api.store.tasks.rows] == [("Gather", True), ("Write", True)]
    [job] = await queued(api.queue)
    assert (job["kind"], job["job_id"], job["conversation_id"]) == (
        WORKFLOW,
        started.json()["job_id"],
        str(conversation_id),
    )
    assert api.client.get(f"/api/workflows/{made['id']}").json()["last_run_at"] is not None


def test_a_built_in_workflow_is_not_run_by_hand(api: Setup) -> None:
    workflow, _ = api.workflows.seed_review()

    assert api.client.post(f"/api/workflows/{workflow.id}/run").status_code == 409


def routine_for(workflow_id: int, cron: str = "0 9 * * *") -> Routine:
    return Routine(cron=cron, next_run_at=NOW, workflow_id=workflow_id, timezone="UTC")


async def test_a_run_falls_back_when_its_model_or_hub_left_the_catalogs() -> None:
    store = FakeStore()
    workflow = make_workflow(
        id=3,
        model="gone",
        mounts=[{"kind": "hub", "mode": "ro", "name": "notes"}, {"kind": "hub", "name": "old"}],
    )

    conversation = await open_run(
        cast("Store", store),
        None,
        workflow,
        conversation_id=uuid.uuid4(),
        origin=Origin.WORKFLOW,
        message=first_message(workflow),
        models={"local"},
        catalog=CATALOG,
    )

    assert conversation.model is None
    assert [(m.kind, m.name) for m in await store.workspace_mounts(conversation.id)] == [
        ("hub", "notes")
    ]
    assert [m.content for m in store.msgs] == ["Do the thing."]


def test_the_first_message_carries_the_first_step() -> None:
    workflow = make_workflow(instructions="Make the paper.", steps=STEPS)

    assert first_message(workflow) == "Make the paper.\n\nStep 1 of 2: Gather\n\nRead the inbox."


def test_the_run_hint_says_nobody_watches_and_tells_a_stepped_run_about_steps() -> None:
    assert run_hint(make_workflow()) == RUN_HINT
    assert run_hint(make_workflow(steps=STEPS)) == f"{RUN_HINT}\n\n{STEPS_HINT}"


async def test_edited_review_instructions_start_the_review() -> None:
    store, queue = FakeStore(), Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    workflows = FakeWorkflowStore(store)
    workflow, trigger = workflows.seed_review()
    workflow.instructions = "Only look for SQL injection."

    assert deliver(client_for(store, queue, workflows=workflows), pull_request()).status_code == 202

    [conversation] = store.convs.values()
    assert store.msgs[0].content.startswith("Only look for SQL injection.\n\n")
    assert (conversation.workflow_id, conversation.routine_id) == (workflow.id, trigger.id)


def test_reviews_turned_off_answer_204_and_start_nothing() -> None:
    store, queue = FakeStore(), Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    workflows = FakeWorkflowStore(store)
    _, trigger = workflows.seed_review()
    trigger.enabled = False

    assert deliver(client_for(store, queue, workflows=workflows), pull_request()).status_code == 204
    assert store.convs == {}


def test_save_workflow_always_asks_cannot_be_saved_and_is_withheld_from_runs() -> None:
    assert SAVE_WORKFLOW in ALWAYS_ASK_TOOLS
    assert SAVE_WORKFLOW in UNSAVEABLE_TOOLS
    assert SAVE_WORKFLOW in RUN_WITHHELD


async def test_the_agent_saves_and_replaces_a_workflow_as_its_own() -> None:
    workflows = FakeWorkflowStore()
    tools = workflow_tools(cast("WorkflowStore", workflows), {"local"}, CATALOG)

    made = await tool(tools, "save_workflow")(
        name="Paper", instructions="Make the paper.", steps=STEPS, model="local"
    )
    replaced = await tool(tools, "save_workflow")(
        id=made.id, name="Paper", instructions="Make a shorter paper."
    )
    listed = await tool(tools, "list_workflows")()

    assert (made.owner, made.model, [s.title for s in made.steps]) == (
        "agent",
        "local",
        ["Gather", "Write"],
    )
    assert (replaced.instructions, replaced.steps, replaced.model) == (
        "Make a shorter paper.",
        [],
        None,
    )
    assert [r.id for r in listed] == [made.id]


async def test_the_agent_cannot_save_over_a_built_in_or_name_an_unknown_hub() -> None:
    workflows = FakeWorkflowStore()
    review, _ = workflows.seed_review()
    tools = workflow_tools(cast("WorkflowStore", workflows), set(), CATALOG)

    over = await tool(tools, "save_workflow")(id=review.id, name="x", instructions="y")
    hub = await tool(tools, "save_workflow")(
        name="x", instructions="y", mounts=[Selection(kind="hub", name="secret")]
    )

    assert (
        over == f"Refused: workflow {review.id} is built in. A person can change it in Workflows."
    )
    assert hub == "Refused: Not in the catalog: secret."
