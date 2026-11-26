import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai.toolsets import FunctionToolset

from dash.agent.deps import TurnDeps
from dash.agent.tools import (
    BAD_ROUTINE_CURSOR,
    SOURCE_PAGE_CHARS,
    RoutinePage,
    routine_tools,
)
from dash.queue import JOBS, ROUTINE, Queue, RoutineFire
from dash.routines.api import ALREADY_RUNNING, BUILTIN_REFUSAL, create_router
from dash.routines.builtin import builtin_specs
from dash.routines.db import RoutineStore
from dash.routines.models import NewRoutine, RoutineChange, RoutineLimits, RoutineOut
from dash.routines.service import RoutineRefusedError, change_routine, create_routine
from dash.workflows import Owner
from tests.fakes import FakeRoutineStore

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
LIMITS = RoutineLimits()
Tool = Callable[..., Awaitable[Any]]
FIVE_MINUTES = "*/5 * * * *"
DAILY = "0 8 * * *"
PROMPT = "Check the build and tell me if it is red."


def tool(toolset: FunctionToolset[TurnDeps], name: str) -> Tool:
    return cast("Tool", toolset.tools[name].function)


def spec(**fields: Any) -> NewRoutine:
    return NewRoutine.model_validate({"name": "Build", "prompt": PROMPT, "cron": DAILY, **fields})


async def queued(queue: Queue) -> list[dict[str, str]]:
    entries = cast("list[tuple[str, dict[str, str]]]", await queue.redis.xrange(JOBS))
    return [fields for _, fields in entries]


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Setup:
    def __init__(self) -> None:
        self.store = FakeRoutineStore()
        self.queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
        self.clock = Clock()
        app = FastAPI()
        app.include_router(
            create_router(
                store=cast("RoutineStore", self.store),
                queue=self.queue,
                limits=LIMITS,
                builtins=builtin_specs("*/5 * * * *", ""),
                clock=self.clock,
            )
        )
        self.client = TestClient(app)


@pytest.fixture
def api() -> Setup:
    return Setup()


async def test_a_person_creates_a_recurring_routine() -> None:
    store = FakeRoutineStore()

    row = await create_routine(store, spec(timezone="America/New_York"), Owner.USER, LIMITS, NOW)

    assert (row.owner, row.enabled, row.mode, row.expires_at, row.last_run_at) == (
        "user",
        True,
        "fast_forward",
        None,
        None,
    )
    assert row.next_run_at == datetime(2026, 11, 8, 13, tzinfo=UTC)


async def test_a_routine_with_no_zone_gets_the_deployments_default() -> None:
    store = FakeRoutineStore()

    row = await create_routine(
        store, spec(), Owner.USER, RoutineLimits(timezone="Europe/Paris"), NOW
    )

    assert row.timezone == "Europe/Paris"
    assert row.next_run_at == datetime(2026, 11, 9, 7, tzinfo=UTC)


async def test_a_one_time_routine_is_stored_in_utc_and_does_not_expire_for_the_agent() -> None:
    store = FakeRoutineStore()

    row = await create_routine(
        store,
        spec(cron=None, run_at=datetime(2026, 11, 20, 9), timezone="America/New_York"),  # noqa: DTZ001
        Owner.AGENT,
        LIMITS,
        NOW,
    )

    assert (row.cron, row.run_at, row.next_run_at, row.expires_at) == (
        None,
        datetime(2026, 11, 20, 14, tzinfo=UTC),
        datetime(2026, 11, 20, 14, tzinfo=UTC),
        None,
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"cron": DAILY, "run_at": NOW + timedelta(days=1)},
        {"cron": None},
        {"cron": "* * * * * *"},
        {"cron": "0 0 31 2 *"},
        {"timezone": "Mars/Base"},
        {"mode": "plan"},
        {"mode": "dangerously_skip"},
        {"name": ""},
        {"name": "x" * 121},
        {"prompt": ""},
        {"prompt": "x" * 8001},
    ],
)
def test_a_routine_with_a_bad_field_is_rejected(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        spec(**fields)


@pytest.mark.parametrize("mode", ["manual", "fast_forward", "auto"])
def test_a_routine_may_run_in_manual_fast_forward_or_auto(mode: str) -> None:
    assert spec(mode=mode).mode == mode


async def test_a_one_time_routine_in_the_past_is_refused() -> None:
    store = FakeRoutineStore()

    with pytest.raises(RoutineRefusedError, match="already passed"):
        await create_routine(
            store, spec(cron=None, run_at=NOW - timedelta(minutes=1)), Owner.USER, LIMITS, NOW
        )

    assert store.rows == {}


async def test_the_agent_floor_is_15_minutes_and_a_persons_is_5() -> None:
    store = FakeRoutineStore()

    with pytest.raises(RoutineRefusedError, match="15-minute floor"):
        await create_routine(store, spec(cron=FIVE_MINUTES), Owner.AGENT, LIMITS, NOW)
    with pytest.raises(RoutineRefusedError, match="5-minute floor"):
        await create_routine(store, spec(cron="* * * * *"), Owner.USER, LIMITS, NOW)
    await create_routine(store, spec(cron="*/15 * * * *"), Owner.AGENT, LIMITS, NOW)
    await create_routine(store, spec(cron=FIVE_MINUTES), Owner.USER, LIMITS, NOW)

    assert len(store.rows) == 2


async def test_the_floor_is_set_by_the_deployment() -> None:
    store = FakeRoutineStore()

    with pytest.raises(RoutineRefusedError, match="60-minute floor"):
        await create_routine(
            store,
            spec(cron="*/30 * * * *"),
            Owner.AGENT,
            RoutineLimits(agent_floor_minutes=60),
            NOW,
        )


async def test_the_agent_cannot_have_more_than_the_cap_of_enabled_routines() -> None:
    store = FakeRoutineStore()
    limits = RoutineLimits(agent_max=2)
    first = await create_routine(store, spec(), Owner.AGENT, limits, NOW)
    await create_routine(store, spec(), Owner.AGENT, limits, NOW)
    await create_routine(store, spec(), Owner.USER, limits, NOW)

    with pytest.raises(RoutineRefusedError, match="already 2 enabled agent routines"):
        await create_routine(store, spec(), Owner.AGENT, limits, NOW)
    await store.update(first.id, enabled=False)
    await create_routine(store, spec(), Owner.AGENT, limits, NOW)


async def test_a_recurring_agent_routine_expires_in_7_days_and_a_persons_never_does() -> None:
    store = FakeRoutineStore()

    agent = await create_routine(store, spec(), Owner.AGENT, LIMITS, NOW)
    person = await create_routine(store, spec(), Owner.USER, LIMITS, NOW)

    assert agent.expires_at == NOW + timedelta(days=7)
    assert person.expires_at is None


async def test_pausing_clears_the_next_run_and_resuming_computes_it_from_now() -> None:
    store = FakeRoutineStore()
    row = await create_routine(store, spec(), Owner.USER, LIMITS, NOW)

    paused = await change_routine(store, row.id, RoutineChange(enabled=False), NOW)
    assert paused is not None
    assert (paused.enabled, paused.next_run_at) == (False, None)
    resumed = await change_routine(
        store, row.id, RoutineChange(enabled=True), NOW + timedelta(days=3)
    )

    assert resumed is not None
    assert (resumed.enabled, resumed.next_run_at) == (True, datetime(2026, 11, 12, 8, tzinfo=UTC))


async def test_renewing_an_expired_agent_routine_sets_a_new_expiry_and_next_run() -> None:
    store = FakeRoutineStore()
    row = await create_routine(store, spec(), Owner.AGENT, LIMITS, NOW)
    expired = NOW + timedelta(days=8)

    renewed = await change_routine(store, row.id, RoutineChange(renew=True), expired)

    assert renewed is not None
    assert renewed.expires_at == expired + timedelta(days=7)
    assert renewed.next_run_at == datetime(2026, 11, 17, 8, tzinfo=UTC)


async def test_renewing_a_routine_that_does_not_expire_is_refused() -> None:
    store = FakeRoutineStore()
    row = await create_routine(store, spec(), Owner.USER, LIMITS, NOW)

    with pytest.raises(RoutineRefusedError, match="does not expire"):
        await change_routine(store, row.id, RoutineChange(renew=True), NOW)


async def test_changing_the_schedule_swaps_one_kind_for_the_other_and_checks_the_floor() -> None:
    store = FakeRoutineStore()
    row = await create_routine(store, spec(), Owner.USER, LIMITS, NOW)
    run_at = NOW + timedelta(days=2)

    one_time = await change_routine(store, row.id, RoutineChange(run_at=run_at), NOW)
    assert one_time is not None
    assert (one_time.cron, one_time.run_at, one_time.next_run_at) == (None, run_at, run_at)
    with pytest.raises(RoutineRefusedError, match="floor"):
        await change_routine(store, row.id, RoutineChange(cron="* * * * *"), NOW)
    recurring = await change_routine(store, row.id, RoutineChange(cron=FIVE_MINUTES), NOW)

    assert recurring is not None
    assert (recurring.cron, recurring.run_at) == (FIVE_MINUTES, None)
    assert recurring.next_run_at == datetime(2026, 11, 8, 12, 5, tzinfo=UTC)


async def test_changing_a_routine_that_is_not_stored_returns_none() -> None:
    assert await change_routine(FakeRoutineStore(), 9, RoutineChange(name="x"), NOW) is None


def test_the_list_has_routines_and_the_two_builtins(api: Setup) -> None:
    api.store.timeline_at["update"] = NOW - timedelta(minutes=3)

    got = api.client.get("/api/routines").json()

    assert got == {
        "routines": [],
        "builtin": [
            {
                "id": "scrape",
                "name": "Fetch ready sources",
                "description": (
                    "Fetches each source whose own interval has passed and remembers anything new."
                ),
                "schedule": "*/5 * * * *",
                "last_run": "2026-11-08T11:57:00Z",
                "next_run": "2026-11-08T12:05:00Z",
                "kind": "builtin",
            },
            {
                "id": "dream",
                "name": "Update the wiki",
                "description": (
                    "Reads recent conversations and memories each night and folds what matters "
                    "into the wiki."
                ),
                "schedule": "",
                "last_run": None,
                "next_run": None,
                "kind": "builtin",
            },
        ],
    }


def test_a_builtin_with_a_schedule_that_does_not_parse_has_no_next_run(api: Setup) -> None:
    app = FastAPI()
    app.include_router(
        create_router(
            store=cast("RoutineStore", api.store),
            queue=api.queue,
            limits=LIMITS,
            builtins=builtin_specs("@hourly", "0 4 * * *"),
            clock=api.clock,
        )
    )

    builtin = {b["id"]: b for b in TestClient(app).get("/api/routines").json()["builtin"]}

    assert (builtin["scrape"]["schedule"], builtin["scrape"]["next_run"]) == ("@hourly", None)
    assert builtin["dream"]["next_run"] == "2026-11-09T04:00:00Z"


@pytest.mark.parametrize("name", ["scrape", "dream"])
def test_a_builtin_cannot_be_changed_run_or_deleted(api: Setup, name: str) -> None:
    responses = [
        api.client.patch(f"/api/routines/{name}", json={"enabled": False}),
        api.client.delete(f"/api/routines/{name}"),
        api.client.post(f"/api/routines/{name}/run"),
    ]

    assert [r.status_code for r in responses] == [409, 409, 409]
    assert {r.json()["detail"] for r in responses} == {BUILTIN_REFUSAL}
    assert api.client.put(f"/api/routines/{name}", json={}).status_code == 405
    assert api.client.get("/api/routines").json()["routines"] == []


def test_a_person_creates_and_reads_a_routine(api: Setup) -> None:
    body = {
        "name": "Build",
        "prompt": PROMPT,
        "cron": DAILY,
        "timezone": "America/New_York",
        "mode": "auto",
        "labels": {"team": "ops"},
    }

    created = api.client.post("/api/routines", json=body)

    assert created.status_code == 201
    assert created.json() == {
        "id": 1,
        "name": "Build",
        "prompt": PROMPT,
        "cron": DAILY,
        "run_at": None,
        "timezone": "America/New_York",
        "owner": "user",
        "mode": "auto",
        "enabled": True,
        "labels": {"team": "ops"},
        "next_run_at": "2026-11-08T13:00:00Z",
        "last_run_at": None,
        "expires_at": None,
        "expired": False,
        "created_at": created.json()["created_at"],
        "workflow_id": 1,
    }
    assert api.client.get("/api/routines").json()["routines"] == [created.json()]


@pytest.mark.parametrize(
    "fields",
    [
        {"cron": DAILY, "run_at": "2027-01-01T00:00:00Z"},
        {"cron": None},
        {"cron": "nonsense"},
        {"timezone": "Mars/Base"},
        {"mode": "plan"},
        {"mode": "dangerously_skip"},
        {"cron": "* * * * *"},
        {"cron": None, "run_at": "2020-01-01T00:00:00Z"},
    ],
)
def test_a_bad_routine_is_rejected_and_nothing_is_stored(
    api: Setup, fields: dict[str, Any]
) -> None:
    response = api.client.post(
        "/api/routines", json={"name": "Build", "prompt": PROMPT, "cron": DAILY, **fields}
    )

    assert response.status_code == 422
    assert api.store.rows == {}


def test_a_routine_is_paused_resumed_and_deleted(api: Setup) -> None:
    api.client.post("/api/routines", json={"name": "B", "prompt": PROMPT, "cron": DAILY})

    paused = api.client.patch("/api/routines/1", json={"enabled": False}).json()
    resumed = api.client.patch("/api/routines/1", json={"enabled": True}).json()
    deleted = api.client.delete("/api/routines/1")

    assert (paused["enabled"], paused["next_run_at"]) == (False, None)
    assert (resumed["enabled"], resumed["next_run_at"]) == (True, "2026-11-09T08:00:00Z")
    assert deleted.status_code == 204
    assert api.client.get("/api/routines").json()["routines"] == []


def test_an_unknown_routine_is_404_for_every_write(api: Setup) -> None:
    codes = [
        api.client.patch("/api/routines/7", json={"enabled": False}).status_code,
        api.client.delete("/api/routines/7").status_code,
        api.client.post("/api/routines/7/run").status_code,
        api.client.delete("/api/routines/seven").status_code,
        api.client.delete(f"/api/routines/{2**64}").status_code,
    ]

    assert codes == [404] * 5


def test_an_expired_routine_is_listed_as_expired_with_no_next_run(api: Setup) -> None:
    row = api.store
    api.client.post("/api/routines", json={"name": "B", "prompt": PROMPT, "cron": DAILY})
    row.rows[1].owner, row.rows[1].expires_at = "agent", NOW - timedelta(hours=1)

    listed = api.client.get("/api/routines").json()["routines"][0]

    assert (listed["expired"], listed["next_run_at"], listed["owner"]) == (True, None, "agent")


async def test_run_now_queues_one_job_and_leaves_the_schedule(api: Setup) -> None:
    api.client.post("/api/routines", json={"name": "B", "prompt": PROMPT, "cron": DAILY})
    before = api.store.rows[1].next_run_at

    response = api.client.post("/api/routines/1/run")

    assert response.status_code == 202
    fire = RoutineFire(due_at=NOW, routine_id=1)
    assert response.json() == {"job_id": fire.job_id}
    assert [(f["kind"], f["conversation_id"]) for f in await queued(api.queue)] == [
        (ROUTINE, fire.conversation_id)
    ]
    assert api.store.rows[1].next_run_at == before


async def test_run_now_while_the_previous_run_is_going_is_refused(api: Setup) -> None:
    api.client.post("/api/routines", json={"name": "B", "prompt": PROMPT, "cron": DAILY})
    await api.store.begin_run(1, "earlier", NOW)

    response = api.client.post("/api/routines/1/run")

    assert (response.status_code, response.json()["detail"]) == (409, ALREADY_RUNNING)
    assert await api.queue.redis.xlen(JOBS) == 0


def test_the_agents_tools_take_no_mode() -> None:
    toolset = routine_tools(cast("RoutineStore", FakeRoutineStore()), LIMITS, Clock())

    names = set(toolset.tools["schedule_routine"].tool_def.parameters_json_schema["properties"])

    assert names == {"name", "prompt", "workflow_id", "cron", "run_at", "timezone"}
    assert set(toolset.tools) == {"list_routines", "schedule_routine", "cancel_routine"}


async def test_the_agent_schedules_a_routine_that_is_always_fast_forward() -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), LIMITS, Clock())

    made = await tool(toolset, "schedule_routine")(
        name="Build", prompt=PROMPT, cron="0 9 * * *", timezone="Europe/London"
    )

    assert isinstance(made, RoutineOut)
    assert (made.owner, made.mode, made.timezone) == (Owner.AGENT, "fast_forward", "Europe/London")
    assert made.expires_at == NOW + timedelta(days=7)
    assert made.next_run_at == datetime(2026, 11, 9, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        (
            {"cron": FIVE_MINUTES},
            "Refused: That schedule runs every 5 minutes, below the 15-minute",
        ),
        ({"cron": None}, "Give either cron or run_at"),
        ({"cron": "0 0 31 2 *"}, "never matches a date"),
        ({"timezone": "Mars/Base"}, "not an IANA time zone"),
    ],
)
async def test_the_agent_is_told_why_a_schedule_was_refused(
    fields: dict[str, Any], reason: str
) -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), LIMITS, Clock())

    got = await tool(toolset, "schedule_routine")(
        **{"name": "B", "prompt": PROMPT, "cron": DAILY, **fields}
    )

    assert isinstance(got, str)
    assert reason in got
    assert store.rows == {}


async def test_the_agent_is_told_the_cap_when_it_is_reached() -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), RoutineLimits(agent_max=1), Clock())
    schedule = tool(toolset, "schedule_routine")
    await schedule(name="A", prompt=PROMPT, cron=DAILY)

    got = await schedule(name="B", prompt=PROMPT, cron=DAILY)

    assert got == "Refused: There are already 1 enabled agent routines."


async def test_the_agent_cancels_a_routine_and_it_stays_listed_as_not_enabled() -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), LIMITS, Clock())
    made = await tool(toolset, "schedule_routine")(name="B", prompt=PROMPT, cron=DAILY)

    cancelled = await tool(toolset, "cancel_routine")(made.id)
    missing = await tool(toolset, "cancel_routine")(99)

    assert isinstance(cancelled, RoutineOut)
    assert (cancelled.enabled, cancelled.next_run_at) == (False, None)
    assert missing == "Refused: routine 99 does not exist."
    assert await store.claim_due(NOW + timedelta(days=2)) == []


async def test_the_agent_lists_routines_a_page_at_a_time() -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), RoutineLimits(agent_max=99), Clock())
    for n in range(5):
        await tool(toolset, "schedule_routine")(name=f"R{n}", prompt=PROMPT, cron=DAILY)
    await store.update(2, enabled=False)
    list_routines = tool(toolset, "list_routines")

    first = await list_routines(limit=2)
    second = await list_routines(limit=2, cursor=first.next_cursor)
    last = await list_routines(limit=2, cursor=second.next_cursor)
    enabled = await list_routines(enabled=True, limit=10)

    assert [[r.id for r in p.routines] for p in (first, second, last)] == [[1, 2], [3, 4], [5]]
    assert (first.total, last.next_cursor) == (5, None)
    assert "next_cursor" not in last.model_dump()
    assert (enabled.total, [r.id for r in enabled.routines]) == (4, [1, 3, 4, 5])
    assert await list_routines(cursor="junk") == BAD_ROUTINE_CURSOR


async def test_a_page_of_routines_fits_in_the_page_size() -> None:
    store = FakeRoutineStore()
    toolset = routine_tools(cast("RoutineStore", store), RoutineLimits(agent_max=99), Clock())
    for n in range(30):
        await tool(toolset, "schedule_routine")(name=f"R{n}", prompt="p" * 3000, cron=DAILY)

    page = await tool(toolset, "list_routines")(limit=30)

    assert isinstance(page, RoutinePage)
    assert len(page.model_dump_json()) <= SOURCE_PAGE_CHARS
    assert page.next_cursor is not None
    assert len(page.routines) < 30
    assert json.loads(page.model_dump_json())["total"] == 30
