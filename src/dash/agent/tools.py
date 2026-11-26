"""The agent's own tools: sandbox, hubs, wiki, web, memories, inbox, sources and artifacts."""

from collections.abc import Callable, Collection, Mapping, Sequence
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
from dash.agent.hubs import Workspaces
from dash.agent.policy import INTERNAL, READ_ONLY
from dash.agent.sandbox import CommandResult, Sandbox
from dash.agent.web import Fetcher, RefusedError
from dash.agent.workspace import Profile
from dash.artifacts import (
    ARTIFACT_ID,
    MAX_CONTENT_CHARS,
    MAX_LANGUAGE_CHARS,
    MAX_SUMMARY_CHARS,
    ArtifactKind,
)
from dash.artifacts import MAX_TITLE_CHARS as MAX_ARTIFACT_TITLE_CHARS
from dash.artifacts.db import ArtifactStore
from dash.artifacts.git import ArtifactGitError
from dash.artifacts.models import (
    ArtifactDetail,
    ArtifactEdit,
    ArtifactSummary,
    PatchError,
)
from dash.artifacts.service import ArtifactService
from dash.catalog import Catalog, Selection
from dash.db import Store, Workflow
from dash.files import FilesError
from dash.inbox import MESSAGE
from dash.inbox.db import InboxStore
from dash.memory import DUPLICATE_DISTANCE, Embedder
from dash.modes import DEFAULT_MODE
from dash.routines import CURSOR_PREFIX as ROUTINE_CURSOR_PREFIX
from dash.routines.db import RoutineStore
from dash.routines.models import NewRoutine, RoutineLimits, RoutineMode, RoutineOut
from dash.routines.service import RoutineRefusedError, create_routine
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
from dash.threads import (
    MAX_NEW_TASKS,
    MAX_NOTE_CHARS,
    MAX_TITLE_CHARS,
    ResolvedBy,
    TaskStatus,
)
from dash.threads.db import TaskLimitError, TaskStore
from dash.threads.models import TaskOut, is_open
from dash.wiki import Wiki
from dash.workflows import Owner
from dash.workflows.db import WorkflowStore
from dash.workflows.models import NewWorkflow, Step, WorkflowOut, settings_refusal, workflow_values

BAD_CURSOR = "Bad cursor. Call list_sources again without a cursor."
BAD_ROUTINE_CURSOR = "Bad cursor. Call list_routines again without a cursor."
ROUTINE_LIMIT_DEFAULT = 25
ROUTINE_LIMIT_MAX = 100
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


class RoutinePage(Page):
    """A page of routines."""

    routines: list[RoutineOut]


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


def sandbox_tools(
    sandbox: Sandbox, profiles: Mapping[str, Profile], workspaces: Workspaces | None = None
) -> FunctionToolset[TurnDeps]:
    """Return the `run_command` tool for the given sandbox and workspace profiles."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool
    async def run_command(ctx: RunContext[TurnDeps], command: str) -> CommandResult:
        """Run a shell command in this conversation's workspace and return its exit code and output.

        The sandbox has git, gh, python3, ripgrep and fd. Commands stop after 90 seconds.
        """
        if workspaces is None:
            profile = profiles.get(ctx.deps.profile, Profile())
        else:
            profile = await workspaces.profile(ctx.deps.profile, ctx.deps.conversation_id)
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


def hub_tools(workspaces: Workspaces) -> FunctionToolset[TurnDeps]:
    """Return the `mount_hub`, `mount_repo` and `publish_hub` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool
    async def mount_hub(ctx: RunContext[TurnDeps], name: str, writable: bool = False) -> str:
        """Load a hub of notes into your workspace at hubs/<name>, read-only unless writable."""
        return await workspaces.mount_hub(ctx.deps.conversation_id, name, writable=writable)

    @tools.tool
    async def mount_repo(ctx: RunContext[TurnDeps], source: str) -> str:
        """Load a repository, given as owner/repo, read-only into your workspace at repos/<name>."""
        return await workspaces.mount_repo(ctx.deps.conversation_id, source)

    @tools.tool
    async def publish_hub(
        ctx: RunContext[TurnDeps], name: str, summary: Annotated[str, Field(max_length=200)]
    ) -> str:
        """Merge your changes to a writable hub back into it, with the summary as the message."""
        return await workspaces.publish_hub(ctx.deps.conversation_id, name, summary)

    return tools


def wiki_tools(wiki: Wiki) -> FunctionToolset[TurnDeps]:
    """Return the `read_wiki` and `search_wiki` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool(metadata=READ_ONLY)
    async def read_wiki(ctx: RunContext[TurnDeps], page: str = "_index") -> str:
        """Return a page of your notes about the person by name. With no name, return the index."""
        return await wiki.read(page, session=str(ctx.deps.conversation_id))

    @tools.tool(metadata=READ_ONLY)
    async def search_wiki(ctx: RunContext[TurnDeps], text: str) -> str:
        """Return the lines of your notes that contain the text, each with its page name."""
        return await wiki.search(text, session=str(ctx.deps.conversation_id))

    return tools


def inbox_tools(
    inbox: InboxStore, artifacts: ArtifactStore | None = None
) -> FunctionToolset[TurnDeps]:
    """Return the `leave_message` tool."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool
    async def leave_message(
        ctx: RunContext[TurnDeps],
        title: Annotated[str, Field(min_length=1, max_length=120)],
        body: Annotated[str, Field(max_length=4000)],
        sources: Annotated[list[str], Field(max_length=10)] | None = None,
        artifact_id: str | None = None,
    ) -> str:
        """Leave the person a note in their inbox, to read later. It needs no answer."""
        data: dict[str, Any] = {"sources": sources or []}
        if artifact_id is not None:
            if artifacts is None or not ARTIFACT_ID.fullmatch(artifact_id):
                return f"Refused: artifact {artifact_id} does not exist."
            artifact = await artifacts.get(artifact_id)
            if artifact is None:
                return f"Refused: artifact {artifact_id} does not exist."
            data["artifact_id"] = artifact.id
            data["artifact_title"] = artifact.title
            data["artifact_kind"] = artifact.kind
        item = await inbox.add(
            kind=MESSAGE,
            title=title,
            body=body,
            data=data,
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
        """List the sources dash checks, by id, with the total that match and a cursor for more."""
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
        """Start checking a source on a schedule, or re-enable and retime one that exists."""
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
        """Pause or resume a source, or change how often it is checked. It cannot delete one."""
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


TaskTitle = Annotated[str, Field(min_length=1, max_length=MAX_TITLE_CHARS)]


def thread_tools(tasks: TaskStore, store: Store) -> FunctionToolset[TurnDeps]:
    """Return the `add_tasks`, `update_task` and `resolve_thread` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool(metadata=INTERNAL)
    async def add_tasks(
        ctx: RunContext[TurnDeps],
        titles: Annotated[list[TaskTitle], Field(min_length=1, max_length=MAX_NEW_TASKS)],
    ) -> list[TaskOut] | str:
        """Add steps to this thread's task list, in order, and return them with their ids."""
        try:
            rows = await tasks.add(ctx.deps.conversation_id, titles)
        except TaskLimitError as ex:
            return f"Refused: {ex}"
        return [TaskOut.from_row(row) for row in rows]

    @tools.tool(metadata=INTERNAL)
    async def update_task(ctx: RunContext[TurnDeps], id: int, status: TaskStatus) -> TaskOut | str:
        """Set a task to pending, in_progress, done or dropped."""
        held = await tasks.get(ctx.deps.conversation_id, id)
        if held is None:
            return f"Refused: this thread has no task {id}."
        if held.fixed and status == TaskStatus.DROPPED:
            return f"Refused: task {id} is fixed and cannot be dropped."
        row = await tasks.set_status(ctx.deps.conversation_id, id, status)
        return TaskOut.from_row(row or held)

    @tools.tool(metadata=INTERNAL)
    async def resolve_thread(
        ctx: RunContext[TurnDeps], note: Annotated[str, Field(max_length=MAX_NOTE_CHARS)]
    ) -> str:
        """Resolve this thread once the person's request is finished, with a one-line note."""
        remaining = [t for t in await tasks.tasks(ctx.deps.conversation_id) if is_open(t)]
        if remaining:
            names = "; ".join(f"#{t.id} {t.title}" for t in remaining)
            return f"Refused: these tasks are still open: {names}."
        await store.resolve_conversation(ctx.deps.conversation_id, ResolvedBy.AGENT, note)
        return "Resolved."

    return tools


def routine_tools(
    routines: RoutineStore, limits: RoutineLimits, clock: Callable[[], datetime]
) -> FunctionToolset[TurnDeps]:
    """Return the `list_routines`, `schedule_routine` and `cancel_routine` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool_plain(metadata=READ_ONLY)
    async def list_routines(
        enabled: bool | None = None,
        limit: Annotated[int, Field(ge=1, le=ROUTINE_LIMIT_MAX)] = ROUTINE_LIMIT_DEFAULT,
        cursor: str | None = None,
    ) -> RoutinePage | str:
        """List the routines, by id, with the total that match and a cursor for more."""
        try:
            after_id = 0 if cursor is None else decode_cursor(cursor, ROUTINE_CURSOR_PREFIX)
        except BadCursorError:
            return BAD_ROUTINE_CURSOR
        now = clock()
        found = await routines.page(after_id, limit + 1, enabled)
        page = fit_page([RoutineOut.from_row(row, now) for row in found[:limit]])
        return RoutinePage(
            next_cursor=(
                encode_cursor(page[-1].id, ROUTINE_CURSOR_PREFIX)
                if len(found) > len(page)
                else None
            ),
            routines=page,
            total=await routines.count(enabled),
        )

    @tools.tool_plain
    async def schedule_routine(
        name: str | None = None,
        prompt: str | None = None,
        workflow_id: int | None = None,
        cron: str | None = None,
        run_at: datetime | None = None,
        timezone: str | None = None,
    ) -> RoutineOut | str:
        """Run a prompt or a workflow on a schedule, as a new conversation each time."""
        now = clock()
        try:
            spec = NewRoutine(
                cron=cron,
                name=name,
                prompt=prompt,
                workflow_id=workflow_id,
                run_at=run_at,
                timezone=timezone,
            )
            row = await create_routine(routines, spec, Owner.AGENT, limits, now)
        except ValidationError as ex:
            return refusal(ex)
        except RoutineRefusedError as ex:
            return f"Refused: {ex}"
        return RoutineOut.from_row(row, now)

    @tools.tool_plain
    async def cancel_routine(id: int) -> RoutineOut | str:
        """Stop a routine from firing. It stays listed, and a person can resume it."""
        row = await routines.update(id, enabled=False, next_run_at=None)
        if row is None:
            return f"Refused: routine {id} does not exist."
        return RoutineOut.from_row(row, clock())

    return tools


def workflow_tools(
    workflows: WorkflowStore, models: Collection[str], catalog: Catalog
) -> FunctionToolset[TurnDeps]:
    """Return the `list_workflows` and `save_workflow` tools."""
    tools = FunctionToolset[TurnDeps]()

    @tools.tool_plain(metadata=READ_ONLY)
    async def list_workflows() -> list[WorkflowOut]:
        """List the saved workflows, with their triggers and when each last ran."""
        rows, triggers, last = (
            await workflows.workflows(),
            await workflows.triggers(),
            await workflows.last_runs(),
        )
        return fit_page(
            [
                WorkflowOut.from_row(
                    row, [t for t in triggers if t.workflow_id == row.id], last.get(row.id)
                )
                for row in rows
            ]
        )

    @tools.tool_plain
    async def save_workflow(
        name: str,
        instructions: str,
        steps: list[Step] | None = None,
        mode: RoutineMode = DEFAULT_MODE,
        model: str | None = None,
        mounts: list[Selection] | None = None,
        id: int | None = None,
    ) -> WorkflowOut | str:
        """Save a workflow, or replace every field of the workflow with the given id."""
        try:
            spec = NewWorkflow(
                instructions=instructions,
                mode=mode,
                model=model,
                mounts=mounts or [],
                name=name,
                steps=steps or [],
            )
        except ValidationError as ex:
            return refusal(ex)
        refused = settings_refusal(spec.model, spec.mounts, models, catalog, spec.steps)
        if refused:
            return f"Refused: {refused}"
        if id is None:
            row = await workflows.add(Workflow(**workflow_values(spec), owner=Owner.AGENT.value))
        else:
            current = await workflows.get(id)
            if current is None:
                return f"Refused: workflow {id} does not exist."
            if current.builtin:
                return f"Refused: workflow {id} is built in. A person can change it in Workflows."
            row = await workflows.update(id, **workflow_values(spec))
            if row is None:
                return f"Refused: workflow {id} does not exist."
        return WorkflowOut.from_row(row, await workflows.triggers(row.id))

    return tools


def artifact_tools(
    service: ArtifactService,
    *,
    profiles: Mapping[str, Profile] | None = None,
    workspaces: Workspaces | None = None,
) -> FunctionToolset[TurnDeps]:
    """Return the git-backed artifact tools: list, read, create and update."""
    tools = FunctionToolset[TurnDeps]()

    async def session_profile(ctx: RunContext[TurnDeps]) -> Profile:
        if workspaces is not None:
            return await workspaces.profile(ctx.deps.profile, ctx.deps.conversation_id)
        return (profiles or {}).get(ctx.deps.profile, Profile())

    @tools.tool(metadata=READ_ONLY)
    async def list_artifacts(
        ctx: RunContext[TurnDeps],
        conversation_only: bool = True,
        query: str | None = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
    ) -> list[ArtifactSummary]:
        """List stored artifacts by id, title, kind, path and current version."""
        rows = await service.store.list(
            conversation_id=ctx.deps.conversation_id if conversation_only else None,
            query=query,
            limit=limit,
        )
        return [ArtifactSummary.from_row(row) for row in rows]

    @tools.tool_plain(metadata=READ_ONLY)
    async def read_artifact(
        id: str, version: Annotated[int | None, Field(ge=1)] = None
    ) -> ArtifactDetail | str:
        """Return an artifact's metadata, version history and content."""
        if not ARTIFACT_ID.fullmatch(id):
            return f"Refused: no artifact with id {id}."
        row = await service.store.get(id)
        if row is None:
            return f"Refused: artifact {id} does not exist."
        try:
            detail = await service.read_detail(row, version)
        except FilesError as ex:
            return f"Refused: {ex}"
        if detail is None:
            return f"Refused: artifact {id} (version {version or 'latest'}) does not exist."
        return detail

    @tools.tool(metadata=READ_ONLY)
    async def create_artifact(
        ctx: RunContext[TurnDeps],
        title: Annotated[str, Field(min_length=1, max_length=MAX_ARTIFACT_TITLE_CHARS)],
        content: Annotated[str | None, Field(min_length=1, max_length=MAX_CONTENT_CHARS)] = None,
        path: str | None = None,
        kind: ArtifactKind = ArtifactKind.MARKDOWN,
        language: Annotated[str | None, Field(max_length=MAX_LANGUAGE_CHARS)] = None,
        summary: Annotated[str, Field(max_length=MAX_SUMMARY_CHARS)] = "",
    ) -> ArtifactSummary | ArtifactDetail | str:
        """Create a new versioned artifact in the `artifacts` hub from inline text or a file."""
        if (content is None) == (path is None):
            return "Refused: pass exactly one of content or path."
        cleaned_title = title.strip()
        if not cleaned_title:
            return "Refused: title cannot be blank."
        try:
            if path is not None:
                row, _rev, version = await service.create_from_workspace(
                    title=cleaned_title,
                    session=str(ctx.deps.conversation_id),
                    profile=await session_profile(ctx),
                    workspace_path=path,
                    summary=summary.strip(),
                    conversation_id=ctx.deps.conversation_id,
                )
            else:
                row, _rev, version = await service.create_inline(
                    title=cleaned_title,
                    content=content or "",
                    kind=kind,
                    language=language.strip() if language else None,
                    summary=summary.strip(),
                    conversation_id=ctx.deps.conversation_id,
                )
        except (ArtifactGitError, FilesError, ValueError) as ex:
            return f"Refused: {ex}"
        await ctx.deps.emit(
            "artifact",
            action="created",
            artifact_kind=row.kind,
            id=row.id,
            title=row.title,
            version=version,
        )
        detail = await service.read_detail(row)
        return detail if detail is not None else ArtifactSummary.from_row(row)

    @tools.tool(metadata=READ_ONLY)
    async def update_artifact(
        ctx: RunContext[TurnDeps],
        id: str,
        content: Annotated[str | None, Field(min_length=1, max_length=MAX_CONTENT_CHARS)] = None,
        path: str | None = None,
        edits: list[ArtifactEdit] | None = None,
        title: Annotated[
            str | None, Field(min_length=1, max_length=MAX_ARTIFACT_TITLE_CHARS)
        ] = None,
        summary: Annotated[str, Field(max_length=MAX_SUMMARY_CHARS)] = "",
    ) -> ArtifactSummary | ArtifactDetail | str:
        """Append a new version to an existing artifact using full content, a file path or edits."""
        if not ARTIFACT_ID.fullmatch(id):
            return f"Refused: no artifact with id {id}."
        provided = sum(item is not None for item in (content, path, edits))
        if provided != 1:
            return "Refused: pass exactly one of content, path or edits."
        cleaned_title = title.strip() if title is not None else None
        if cleaned_title is not None and not cleaned_title:
            return "Refused: title cannot be blank."
        try:
            if path is not None:
                result = await service.update_from_workspace(
                    id,
                    session=str(ctx.deps.conversation_id),
                    profile=await session_profile(ctx),
                    workspace_path=path,
                    summary=summary.strip(),
                    title=cleaned_title,
                    conversation_id=ctx.deps.conversation_id,
                )
            elif edits is not None:
                result = await service.update_edits(
                    id,
                    edits=edits,
                    summary=summary.strip(),
                    title=cleaned_title,
                    conversation_id=ctx.deps.conversation_id,
                )
            else:
                result = await service.update_inline(
                    id,
                    content=content or "",
                    summary=summary.strip(),
                    title=cleaned_title,
                    conversation_id=ctx.deps.conversation_id,
                )
        except (ArtifactGitError, PatchError, FilesError, ValueError) as ex:
            return f"Refused: {ex}"
        if result is None:
            return f"Refused: artifact {id} does not exist."
        row, _rev, version = result
        await ctx.deps.emit(
            "artifact",
            action="updated",
            artifact_kind=row.kind,
            id=row.id,
            title=row.title,
            version=version,
        )
        detail = await service.read_detail(row)
        return detail if detail is not None else ArtifactSummary.from_row(row)

    return tools
