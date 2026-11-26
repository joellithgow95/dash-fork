import json
from collections.abc import Awaitable, Callable
from typing import Any, cast

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall
from pydantic_ai.toolsets import FunctionToolset
from sqlalchemy.dialects import postgresql

from dash.agent.deps import TurnDeps
from dash.agent.policy import ADD_SOURCE, ASK, CHANGE_SOURCE, DEFAULT_RULES, PUBLISH_HUB, ToolPolicy
from dash.agent.tools import (
    BAD_CURSOR,
    SOURCE_PAGE_CHARS,
    SourcePage,
    SourceRow,
    source_tools,
)
from dash.db import Store
from dash.inbox.api import create_router
from dash.inbox.db import InboxStore
from dash.nango import Nango
from dash.queue import Queue
from dash.sources.api import WEB_URL_PROBLEM
from dash.sources.api import create_router as create_sources_router
from dash.sources.common import Source
from dash.sources.db import (
    BadCursorError,
    SourceFilter,
    SourceStore,
    decode_cursor,
    encode_cursor,
)
from dash.web import create_app
from dash.worker import Worker
from tests.fakes import (
    Chunk,
    FakeEmbedder,
    FakeExtractor,
    FakeInboxStore,
    FakeSourceStore,
    FakeStore,
    ScriptedModel,
)
from tests.test_inbox import Rig, tool_returns

Tool = Callable[..., Awaitable[Any]]


def tool(toolset: FunctionToolset[TurnDeps], name: str) -> Tool:
    return cast("Tool", toolset.tools[name].function)


def setup() -> tuple[FakeSourceStore, FunctionToolset[TurnDeps]]:
    store = FakeSourceStore()
    return store, source_tools(cast("SourceStore", store))


async def seed(store: FakeSourceStore, count: int, kind: str = "hackernews") -> None:
    for n in range(count):
        await store.add(Source(kind, f"https://example.com/{n}"), 60)


async def walk(list_sources: Tool, cursor: str | None = None, **filters: Any) -> list[SourcePage]:
    pages = [await list_sources(**filters, cursor=cursor)]
    while pages[-1].next_cursor:
        pages.append(await list_sources(**filters, cursor=pages[-1].next_cursor))
    return pages


async def test_a_listing_holds_the_fields_of_the_http_api() -> None:
    store, toolset = setup()
    await seed(store, 1, "web")

    page = await tool(toolset, "list_sources")()

    assert page.total == 1
    assert page.model_dump(mode="json") == {
        "sources": [
            {
                "id": 1,
                "kind": "web",
                "target": "https://example.com/0",
                "every_minutes": 60,
                "enabled": True,
                "checked_at": None,
            }
        ],
        "total": 1,
    }


async def test_filters_narrow_the_list_and_the_total() -> None:
    store, toolset = setup()
    await seed(store, 3)
    await seed(store, 38, "web")
    await store.update(1, enabled=False)
    await store.add(Source("hackernews", "https://Example.com/HN"), 60)

    list_sources = tool(toolset, "list_sources")
    disabled = await list_sources(kind="hackernews", enabled=False)
    shouting = await list_sources(contains="EXAMPLE.COM/HN")

    assert [s.id for s in disabled.sources] == [1]
    assert disabled.total == 1
    assert [s.target for s in shouting.sources] == ["https://Example.com/HN"]
    assert (await list_sources(kind="hackernews")).total == 4
    assert (await list_sources()).total == 42


async def test_a_short_list_has_no_cursor() -> None:
    store, toolset = setup()
    await seed(store, 3)

    page = await tool(toolset, "list_sources")()

    assert (len(page.sources), page.total, page.next_cursor) == (3, 3, None)


async def test_walking_the_pages_visits_every_source_once() -> None:
    store, toolset = setup()
    await seed(store, 60)

    pages = await walk(tool(toolset, "list_sources"), limit=25)

    assert [len(p.sources) for p in pages] == [25, 25, 10]
    assert [s.id for p in pages for s in p.sources] == list(range(1, 61))
    assert {p.total for p in pages} == {60}


async def test_a_source_added_mid_walk_appears_once() -> None:
    store, toolset = setup()
    await seed(store, 30)
    list_sources = tool(toolset, "list_sources")
    first = await list_sources(limit=10)

    await store.add(Source("web", "https://example.com/new"), 60)
    rest = await walk(list_sources, limit=10, cursor=first.next_cursor)

    ids = [s.id for s in first.sources] + [s.id for p in rest for s in p.sources]
    assert ids == list(range(1, 32))


async def test_a_source_removed_mid_walk_does_not_shift_the_next_page() -> None:
    store, toolset = setup()
    await seed(store, 20)
    list_sources = tool(toolset, "list_sources")
    first = await list_sources(limit=10)

    await store.delete(10)
    second = await list_sources(limit=10, cursor=first.next_cursor)

    assert [s.id for s in second.sources] == list(range(11, 21))


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "garbage",
        "12",
        "c291cmNlOjEyYQ==",
        "c291cmNlOi0x",
        "c291cmNlOjk5OTk5OTk5OTk5OTk5OTk5OTk5",
    ],
)
async def test_a_foreign_cursor_is_an_error_not_an_empty_page(cursor: str) -> None:
    store, toolset = setup()
    await seed(store, 3)

    assert await tool(toolset, "list_sources")(cursor=cursor) == BAD_CURSOR


def test_a_cursor_round_trips_and_nothing_else_decodes() -> None:
    assert decode_cursor(encode_cursor(42)) == 42
    for foreign in ("", "42", "!!!", encode_cursor(1) + "x", "c291cmNlOiA0Mg=="):
        with pytest.raises(BadCursorError):
            decode_cursor(foreign)


async def test_a_page_cut_by_the_size_cap_continues_from_its_last_row() -> None:
    store, toolset = setup()
    for n in range(25):
        await store.add(Source("web", f"https://example.com/{n:02}/" + "x" * 1980), 60)
    list_sources = tool(toolset, "list_sources")

    pages = await walk(list_sources)

    assert 0 < len(pages[0].sources) < 25
    assert pages[0].next_cursor == encode_cursor(pages[0].sources[-1].id)
    assert all(len(p.model_dump_json()) <= SOURCE_PAGE_CHARS for p in pages)
    assert [s.id for p in pages for s in p.sources] == list(range(1, 26))


async def test_a_page_always_holds_one_source() -> None:
    store, toolset = setup()
    await seed(store, 2)

    page = await tool(toolset, "list_sources")(limit=1)

    assert len(page.sources) == 1
    assert page.next_cursor == encode_cursor(1)


async def test_add_source_stores_it_enabled_with_the_default_interval() -> None:
    store, toolset = setup()

    row = await tool(toolset, "add_source")(kind="web", target="https://example.com/")

    assert isinstance(row, SourceRow)
    assert (row.enabled, row.every_minutes) == (True, 60)
    assert [r.target for r in await store.sources()] == ["https://example.com/"]


async def test_adding_an_existing_source_updates_it() -> None:
    store, toolset = setup()
    add_source = tool(toolset, "add_source")
    first = await add_source(kind="web", target="https://example.com/")
    await store.update(first.id, enabled=False)

    again = await add_source(kind="web", target="https://example.com/", every_minutes=15)

    assert (again.id, again.enabled, again.every_minutes) == (first.id, True, 15)
    assert len(await store.sources()) == 1


async def test_change_source_leaves_a_route_alone() -> None:
    store, toolset = setup()
    row = await tool(toolset, "add_source")(kind="web", target="https://example.com/")
    await store.update(row.id, route="flag")

    await tool(toolset, "change_source")(id=row.id, enabled=False)

    assert [r.route for r in await store.sources()] == ["flag"]


async def test_change_source_pauses_retimes_and_never_deletes() -> None:
    store, toolset = setup()
    await seed(store, 1)
    change_source = tool(toolset, "change_source")

    paused = await change_source(id=1, enabled=False)
    retimed = await change_source(id=1, every_minutes=120)

    assert (paused.enabled, retimed.enabled, retimed.every_minutes) == (False, False, 120)
    assert [s.id for s in (await tool(toolset, "list_sources")()).sources] == [1]
    assert sorted(toolset.tools) == ["add_source", "change_source", "list_sources"]


async def test_changing_an_unknown_source_says_it_does_not_exist() -> None:
    _, toolset = setup()

    assert await tool(toolset, "change_source")(id=9, enabled=False) == (
        "Refused: source 9 does not exist."
    )


@pytest.mark.parametrize(
    ("args", "detail"),
    [
        ({"kind": "web", "target": "ftp://example.com/"}, WEB_URL_PROBLEM),
        ({"kind": "web", "target": "https://e.com/", "every_minutes": 1}, "every_minutes"),
        ({"kind": "rss", "target": "https://e.com/"}, "kind"),
        ({"kind": "web", "target": ""}, "target"),
    ],
)
async def test_add_source_refuses_what_the_http_api_refuses(
    args: dict[str, Any], detail: str
) -> None:
    store, toolset = setup()
    app = FastAPI()
    app.include_router(create_sources_router(store=cast("SourceStore", FakeSourceStore())))

    refused = await tool(toolset, "add_source")(**args)
    over_http = TestClient(app).post("/api/sources", json=args)

    assert over_http.status_code == 422
    assert refused.startswith("Refused: ")
    assert detail in refused
    assert detail in json.dumps(over_http.json())
    assert await store.sources() == []


async def test_change_source_refuses_an_interval_the_http_api_refuses() -> None:
    store, toolset = setup()
    await seed(store, 1)
    app = FastAPI()
    app.include_router(create_sources_router(store=cast("SourceStore", store)))

    refused = await tool(toolset, "change_source")(id=1, every_minutes=1)
    over_http = TestClient(app).patch("/api/sources/1", json={"every_minutes": 1})

    assert over_http.status_code == 422
    assert "every_minutes" in refused
    assert (await store.sources())[0].every_minutes == 60


def test_both_write_tools_ask_by_default() -> None:
    policy = ToolPolicy.parse("")

    assert DEFAULT_RULES[ADD_SOURCE] == DEFAULT_RULES[CHANGE_SOURCE] == ASK
    assert DEFAULT_RULES[PUBLISH_HUB] == ASK
    assert [policy.verdict(n) for n in (ADD_SOURCE, CHANGE_SOURCE, "list_sources")] == [
        "ask",
        "ask",
        "auto",
    ]
    assert ToolPolicy.parse('{"add_source": "auto"}').verdict(ADD_SOURCE) == "auto"


def test_the_filter_compiles_to_a_case_insensitive_match() -> None:
    clauses = SourceFilter(contains="100%_a", enabled=False, kind="web").clauses()

    sql = " AND ".join(str(c.compile(dialect=postgresql.dialect())) for c in clauses)

    assert "sources.target ILIKE" in sql
    assert "ESCAPE" in sql
    assert SourceFilter().clauses() == []


def call(name: str, args: dict[str, Any], call_id: str = "c1") -> dict[int, DeltaToolCall]:
    return {0: DeltaToolCall(name=name, json_args=json.dumps(args), tool_call_id=call_id)}


async def source_rig(*responses: list[Chunk]) -> tuple[Rig, FakeSourceStore]:
    store, inbox, sources = FakeStore(), FakeInboxStore(), FakeSourceStore()
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    model = ScriptedModel(*responses)
    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=queue,
        agent=model.engine(
            [source_tools(cast("SourceStore", sources))], policy=ToolPolicy.parse("")
        ),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
    )
    app = create_app(
        store=cast("Store", store),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        routers=[create_router(store=cast("InboxStore", inbox), queue=queue)],
    )
    conv = await store.create_conversation()
    await store.add_message(conv.id, "user", "follow it")
    return Rig(worker, store, inbox, queue, model, conv.id, [], TestClient(app)), sources


def returned_json(r: Rig) -> str:
    return next(
        part.model_response_str()
        for message in r.model.requests[-1]
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    )


ADD = {"kind": "web", "target": "https://example.com/", "every_minutes": 30}


async def test_add_source_waits_for_approval_then_stores_it() -> None:
    r, sources = await source_rig([call("add_source", ADD)], ["Following."])

    await r.chat("t1")
    assert await sources.sources() == []
    item = r.inbox.rows[0]
    assert (item.data["tool"], item.data["args"]) == ("add_source", ADD)

    job_id = r.client.post(f"/api/inbox/{item.id}/resolve", json={"decision": "allow"}).json()[
        "job_id"
    ]
    await r.resume(job_id, [item.id])

    assert [(s.kind, s.target, s.every_minutes) for s in await sources.sources()] == [
        ("web", "https://example.com/", 30)
    ]


async def test_a_denied_add_source_stores_nothing() -> None:
    r, sources = await source_rig([call("add_source", ADD)], ["Okay."])
    await r.chat("t1")
    item_id = r.inbox.rows[0].id

    job_id = r.client.post(f"/api/inbox/{item_id}/resolve", json={"decision": "deny"}).json()[
        "job_id"
    ]
    await r.resume(job_id, [item_id])

    assert await sources.sources() == []
    assert tool_returns(r.model.requests[-1]) == ["The person denied this call."]


async def test_change_source_waits_for_approval() -> None:
    r, sources = await source_rig([call("change_source", {"id": 1, "enabled": False})], ["Done."])
    await sources.add(Source("web", "https://example.com/"), 60)

    await r.chat("t1")

    assert (await sources.sources())[0].enabled is True
    assert r.inbox.rows[0].data["tool"] == "change_source"


async def test_list_sources_runs_without_approval() -> None:
    r, sources = await source_rig([call("list_sources", {})], ["One."])
    await sources.add(Source("web", "https://example.com/"), 60)

    await r.chat("t1")

    assert r.inbox.rows == []
    sent = json.loads(returned_json(r))
    assert sent["total"] == 1
    assert "next_cursor" not in sent


async def test_a_limit_above_the_maximum_is_rejected_naming_it() -> None:
    r, _ = await source_rig([call("list_sources", {"limit": 500})], ["Oops."])

    await r.chat("t1")

    retried = [
        part
        for message in r.model.requests[-1]
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.outcome == "retried"
    ]
    assert len(retried) == 1
    assert "less than or equal to 100" in retried[0].model_response_str()
