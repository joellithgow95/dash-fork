"""The agent's own tools: sandbox commands, web pages, memories, inbox messages and sources."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import accumulate
from typing import Annotated, Any

import httpx
from pydantic import (
    BaseModel,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
)
from pydantic_ai import RunContext
from pydantic_ai.toolsets import FunctionToolset

from dash.agent.deps import TurnDeps
from dash.agent.policy import READ_ONLY
from dash.agent.sandbox import CommandResult, Sandbox
from dash.agent.web import Fetcher, RefusedError
from dash.agent.workspace import Profile
from dash.db import Store
from dash.inbox import MESSAGE
from dash.inbox.db import InboxStore
from dash.memory import DUPLICATE_DISTANCE, Embedder
from dash.sources.api import (
    DEFAULT_MINUTES,
    NewSource,
    SourceChange,
    web_url_problem,
)
from dash.sources.common import Source
from dash.sources.db import (
    BadCursorError,
    SourceFilter,
    SourceStore,
    decode_cursor,
    encode_cursor,
)

BAD_CURSOR = "Bad cursor. Call list_sources again without a cursor."
MEMORY_RESULTS = 8
PAGE_ENVELOPE_CHARS = 200
SOURCE_LIMIT_DEFAULT = 25
SOURCE_LIMIT_MAX = 100
SOURCE_PAGE_CHARS = 20_000


class MemoryHit(BaseModel):
    """A stored memory and how far it is from the query (0 is identical)."""

    content: str
    distance: float


class SourceRow(BaseModel, from_attributes=True):
    """A source the person has set up and when it was last checked."""

    checked_at: datetime | None
    enabled: bool
    every_minutes: int
    id: int
    kind: str
    target: str


class Page(BaseModel):
    """How many rows match in all, and where the next page starts if there is one."""

    next_cursor: str | None = None
    total: int

    @model_serializer(mode="wrap")
    def _without_empty_cursor(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Leave out `next_cursor` on the last page."""
        data: dict[str, Any] = handler(self)
        if self.next_cursor is None:
            del data["next_cursor"]
        return data


class SourcePage(Page):
    """A page of sources."""

    sources: list[SourceRow]


def fit_page[Row: BaseModel](rows: Sequence[Row]) -> list[Row]:
    """Return the leading rows that fit in a page of text, and always at least the first."""
    sizes = accumulate(len(row.model_dump_json()) + 1 for row in rows)
    fitting = sum(size <= SOURCE_PAGE_CHARS - PAGE_ENVELOPE_CHARS for size in sizes)
    return list(rows[: max(fitting, 1)])


def refusal(ex: ValidationError) -> str:
    """Return a refusal that names each field the given validation error rejected."""
    return "Refused: " + "; ".join(
        f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in ex.errors()
    )


def sandbox_tools(sandbox: Sandbox, profiles: Mapping[str, Profile]) -> FunctionToolset[TurnDeps]:
    """Return the `run_command` tool for the given sandbox and workspace profiles."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool
    async def run_command(ctx: RunContext[TurnDeps], command: str) -> CommandResult:
        """Run a shell command in this conversation's workspace and return its exit code and output.

        The sandbox has git, gh, python3, ripgrep and fd. Commands stop after 90 seconds.
        """
        profile = profiles.get(ctx.deps.profile, Profile())
        return await sandbox.run(command, session=str(ctx.deps.conversation_id), profile=profile)

    return tools


def web_tools(fetcher: Fetcher) -> FunctionToolset[TurnDeps]:
    """Return the `fetch_url` tool."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool_plain(metadata=READ_ONLY)
    async def fetch_url(url: str) -> str:
        """Fetch a public http or https page and return its status, final URL and text."""
        try:
            return await fetcher.fetch(url)
        except RefusedError as ex:
            return f"Refused: {ex}"
        except httpx.HTTPError as ex:
            return f"Failed: {ex}"

    return tools


def memory_tools(store: Store, embedder: Embedder) -> FunctionToolset[TurnDeps]:
    """Return the `search_memories` and `remember` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool_plain(metadata=READ_ONLY)
    async def search_memories(query: str) -> list[MemoryHit]:
        """Return the stored memories nearest the given query."""
        hits = await store.search_memories(await embedder.embed(query), MEMORY_RESULTS)
        return [MemoryHit(content=m.content, distance=round(d, 4)) for m, d in hits]

    @tools.tool_plain
    async def remember(fact: str) -> str:
        """Store a durable fact about the user, written as one short sentence."""
        embedding = await embedder.embed(fact)
        nearest = await store.search_memories(embedding, 1)
        if nearest and nearest[0][1] < DUPLICATE_DISTANCE:
            return f"Already known: {nearest[0][0].content}"
        await store.add_memory(fact, embedding, source="agent")
        return "Remembered."

    return tools


def inbox_tools(inbox: InboxStore) -> FunctionToolset[TurnDeps]:
    """Return the `leave_message` tool."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool
    async def leave_message(
        ctx: RunContext[TurnDeps],
        title: Annotated[str, Field(min_length=1, max_length=120)],
        body: Annotated[str, Field(max_length=4000)],
        sources: Annotated[list[str], Field(max_length=10)] | None = None,
    ) -> str:
        """Leave the person a note in their inbox, to read later. It needs no answer.

        Use it for something worth keeping that should outlive this chat, with the URLs it
        came from as sources.
        """
        item = await inbox.add(
            kind=MESSAGE,
            title=title,
            body=body,
            data={"sources": sources or []},
            conversation_id=ctx.deps.conversation_id,
            job_id=ctx.deps.job_id,
        )
        return f"Left message {item.id} in the inbox."

    return tools


def source_tools(sources: SourceStore) -> FunctionToolset[TurnDeps]:
    """Return the `list_sources`, `add_source` and `change_source` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool_plain(metadata=READ_ONLY)
    async def list_sources(
        kind: str | None = None,
        enabled: bool | None = None,
        contains: str | None = None,
        limit: Annotated[int, Field(ge=1, le=SOURCE_LIMIT_MAX)] = SOURCE_LIMIT_DEFAULT,
        cursor: str | None = None,
    ) -> SourcePage | str:
        """List the sources dash checks, by id, with the total that match and a cursor for more.

        Filter by kind, by enabled, or by text in the target. When the result has a next_cursor,
        pass it back unchanged as cursor to get the next page.
        """
        try:
            after_id = 0 if cursor is None else decode_cursor(cursor)
        except BadCursorError:
            return BAD_CURSOR
        where = SourceFilter(contains=contains, enabled=enabled, kind=kind)
        found = await sources.page(where, after_id, limit + 1)
        page = fit_page([SourceRow.model_validate(row) for row in found[:limit]])
        return SourcePage(
            next_cursor=encode_cursor(page[-1].id) if len(found) > len(page) else None,
            sources=page,
            total=await sources.count(where),
        )

    @tools.tool_plain
    async def add_source(
        kind: str, target: str, every_minutes: int = DEFAULT_MINUTES
    ) -> SourceRow | str:
        """Start checking a source on a schedule, or re-enable and retime one that exists.

        A person approves first. A web source needs an http or https URL as its target.
        """
        try:
            body = NewSource(kind=kind, target=target, every_minutes=every_minutes)
        except ValidationError as ex:
            return refusal(ex)
        problem = web_url_problem(body)
        if problem:
            return f"Refused: {problem}"
        row = await sources.add(Source(body.kind, body.target), body.every_minutes)
        return SourceRow.model_validate(row)

    @tools.tool_plain
    async def change_source(
        id: int, enabled: bool | None = None, every_minutes: int | None = None
    ) -> SourceRow | str:
        """Pause or resume a source, or change how often it is checked. It cannot delete one.

        A person approves first.
        """
        try:
            change = SourceChange(enabled=enabled, every_minutes=every_minutes)
        except ValidationError as ex:
            return refusal(ex)
        row = await sources.update(id, **change.model_dump(exclude_none=True))
        return (
            f"Refused: source {id} does not exist."
            if row is None
            else SourceRow.model_validate(row)
        )

    return tools
