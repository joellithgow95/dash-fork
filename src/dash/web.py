import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dash import telemetry
from dash.catalog import Catalog, Selection
from dash.config import Settings
from dash.db import Conversation, Memory, Store
from dash.files import WIKI_HUB, FileNotFoundError_
from dash.files.api import map_files_error
from dash.files.client import FilesBackend, FilesClient
from dash.memory import Embedder
from dash.model_catalog import DEFAULT_MODEL, ModelCatalog
from dash.modes import DEFAULT_MODE, Mode
from dash.nango import Nango
from dash.origin import Origin
from dash.queue import Queue
from dash.threads import Facts, ResolvedBy, State, Status
from dash.threads.db import TaskStore
from dash.threads.models import TaskOut, state_of
from dash.wiki import PAGE_NAME, page_title

STATIC = Path(__file__).parent / "static"
DEFAULT_CONVERSATIONS = 50
MAX_CONVERSATIONS = 200
INDEX = STATIC / "app" / "index.html"
NO_CACHE = {"cache-control": "no-cache"}
NO_FACTS = Facts()


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)


class ModeChange(BaseModel):
    mode: Mode


class ModelChange(BaseModel):
    model: str


class Workspace(BaseModel):
    mounts: list[Selection]


class NewMemory(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    tags: list[str] = Field(default_factory=list[str])


class WikiPageSummary(BaseModel):
    chars: int
    name: str
    title: str
    updated_at: datetime


class WikiPageDetail(BaseModel):
    content: str
    name: str
    title: str
    updated_at: datetime


def thread_json(
    conversation: Conversation, facts: Facts = NO_FACTS, job_id: str | None = None
) -> dict[str, Any]:
    """Return a conversation's thread fields: its status, derived state, progress and job."""
    state = state_of(conversation, facts, working=job_id is not None)
    resolved_at = conversation.resolved_at
    return {
        "status": conversation.status,
        "state": state.value,
        "tasks": {"done": facts.closed, "total": facts.total},
        "resolved_at": resolved_at.isoformat() if resolved_at else None,
        "resolved_by": conversation.resolved_by,
        "resolved_note": conversation.resolved_note,
        "job_id": job_id if state == State.WORKING else None,
    }


def conversation_json(
    conversation: Conversation, facts: Facts = NO_FACTS, job_id: str | None = None
) -> dict[str, Any]:
    return {
        "id": str(conversation.id),
        "title": conversation.title,
        "mode": conversation.mode,
        "model": conversation.model,
        "origin": conversation.origin,
        "workflow_id": conversation.workflow_id,
        "routine_id": conversation.routine_id,
        "updated_at": conversation.updated_at.isoformat(),
        **thread_json(conversation, facts, job_id),
    }


def memory_json(memory: Memory, distance: float | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": memory.id,
        "content": memory.content,
        "source": memory.source,
        "tags": memory.tags,
        "created_at": memory.created_at.isoformat() if memory.created_at else None,
    }
    if distance is not None:
        out["distance"] = round(distance, 4)
    return out


def create_app(
    *,
    store: Store,
    queue: Queue,
    embedder: Embedder,
    nango: Nango,
    catalog: Catalog | None = None,
    models: ModelCatalog | None = None,
    files: FilesBackend | None = None,
    wiki_enabled: bool = False,
    public: dict[str, str] | None = None,
    routers: Sequence[APIRouter] = (),
    tasks: TaskStore | None = None,
    allow_skip: bool = True,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    app = FastAPI(title="dash", docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    @app.get("/c/{conversation_id}")
    @app.get("/memories")
    @app.get("/memories/{memory_id}")
    @app.get("/apps")
    @app.get("/data")
    @app.get("/live")
    @app.get("/inbox")
    @app.get("/timeline")
    @app.get("/sources")
    @app.get("/sources/{source_id}")
    @app.get("/threads")
    @app.get("/workflows")
    @app.get("/workflows/{workflow_id}")
    @app.get("/routines")
    @app.get("/routines/{routine_id}")
    @app.get("/rules")
    @app.get("/rules/{rule_id}")
    @app.get("/wiki")
    @app.get("/wiki/{name}")
    @app.get("/artifacts")
    @app.get("/artifacts/{artifact_id}")
    @app.get("/files")
    @app.get("/files/{hub}")
    async def index() -> FileResponse:
        if not INDEX.exists():
            raise HTTPException(503, "The web app is not built. Run npm run build in webui/app.")
        return FileResponse(INDEX, headers=NO_CACHE)

    async def described(rows: Sequence[Conversation]) -> list[dict[str, Any]]:
        facts = await store.thread_facts([row.id for row in rows])
        running = await queue.unfinished()
        return [
            conversation_json(row, facts.get(row.id, NO_FACTS), running.get(str(row.id)))
            for row in rows
        ]

    async def one(conversation: Conversation) -> dict[str, Any]:
        return (await described([conversation]))[0]

    @app.get("/api/config")
    async def config() -> dict[str, Any]:
        return {"nango": nango.enabled, "allow_skip": allow_skip, **(public or {})}

    @app.get("/api/conversations")
    async def conversations(
        origin: Annotated[list[Origin] | None, Query()] = None,
        q: str | None = None,
        status: Status | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_CONVERSATIONS)] = DEFAULT_CONVERSATIONS,
    ) -> list[dict[str, Any]]:
        rows = await store.conversations(limit, origins=origin or (), query=q, status=status)
        return await described(rows)

    @app.post("/api/conversations", status_code=201)
    async def create_conversation() -> dict[str, Any]:
        conversation = await store.create_conversation()
        return {
            "id": str(conversation.id),
            "title": conversation.title,
            "mode": conversation.mode,
            "model": conversation.model,
            "origin": conversation.origin,
            **thread_json(conversation),
        }

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return await one(conversation)

    @app.put("/api/conversations/{conversation_id}/mode")
    async def set_mode(conversation_id: uuid.UUID, body: ModeChange) -> dict[str, Any]:
        if body.mode == Mode.DANGEROUSLY_SKIP and not allow_skip:
            raise HTTPException(422, "dangerously_skip is disabled by AGENT_ALLOW_SKIP.")
        conversation = await store.set_conversation_mode(conversation_id, body.mode)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return await one(conversation)

    @app.get("/api/models")
    async def list_models() -> list[dict[str, str]]:
        return (models or ModelCatalog()).listing()

    @app.put("/api/conversations/{conversation_id}/model")
    async def set_model(conversation_id: uuid.UUID, body: ModelChange) -> dict[str, Any]:
        known = body.model == DEFAULT_MODEL or (models or ModelCatalog()).holds(body.model)
        if not known:
            raise HTTPException(422, f"No such model: {body.model}.")
        stored = None if body.model == DEFAULT_MODEL else body.model
        conversation = await store.set_conversation_model(conversation_id, stored)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return await one(conversation)

    @app.post("/api/conversations/{conversation_id}/plan/approve")
    async def approve_plan(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        if conversation.mode != Mode.PLAN:
            raise HTTPException(409, "The conversation is not in plan mode.")
        approved = await store.set_conversation_mode(conversation_id, DEFAULT_MODE)
        return await one(approved or conversation)

    @app.post("/api/conversations/{conversation_id}/read", status_code=204)
    async def mark_read(conversation_id: uuid.UUID) -> None:
        if not await store.mark_conversation_read(conversation_id):
            raise HTTPException(404, "No such conversation.")

    @app.post("/api/conversations/{conversation_id}/resolve")
    async def resolve(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        facts = await store.thread_facts([conversation_id])
        if facts.get(conversation_id, NO_FACTS).needs:
            raise HTTPException(409, "Answer the thread's approvals before resolving it.")
        resolved = await store.resolve_conversation(conversation_id, ResolvedBy.USER)
        return await one(resolved or conversation)

    @app.post("/api/conversations/{conversation_id}/reopen")
    async def reopen(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.reopen_conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return await one(conversation)

    @app.get("/api/conversations/{conversation_id}/tasks")
    async def thread_tasks(conversation_id: uuid.UUID) -> list[TaskOut]:
        if await store.conversation(conversation_id) is None:
            raise HTTPException(404, "No such conversation.")
        if tasks is None:
            return []
        return [TaskOut.from_row(row) for row in await tasks.tasks(conversation_id)]

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    async def delete_conversation(conversation_id: uuid.UUID) -> None:
        if not await store.delete_conversation(conversation_id):
            raise HTTPException(404, "No such conversation.")

    @app.get("/api/workspace")
    async def workspace_catalog() -> dict[str, Any]:
        return (catalog or Catalog()).model_dump()

    @app.get("/api/conversations/{conversation_id}/workspace")
    async def workspace(conversation_id: uuid.UUID) -> dict[str, Any]:
        if await store.conversation(conversation_id) is None:
            raise HTTPException(404, "No such conversation.")
        rows = await store.workspace_mounts(conversation_id)
        return {"mounts": [{"kind": m.kind, "name": m.name, "mode": m.mode} for m in rows]}

    @app.put("/api/conversations/{conversation_id}/workspace")
    async def set_workspace(conversation_id: uuid.UUID, body: Workspace) -> dict[str, Any]:
        if await store.conversation(conversation_id) is None:
            raise HTTPException(404, "No such conversation.")
        unknown = [m.name for m in body.mounts if not (catalog or Catalog()).holds(m)]
        if unknown:
            raise HTTPException(422, f"Not in the catalog: {', '.join(unknown)}.")
        await store.set_workspace_mounts(
            conversation_id, [(m.kind, m.name, m.mode) for m in body.mounts]
        )
        return body.model_dump()

    @app.get("/api/conversations/{conversation_id}/messages")
    async def messages(conversation_id: uuid.UUID) -> list[dict[str, Any]]:
        return [
            {"id": m.id, "role": m.role, "content": m.content, "events": m.events or []}
            for m in await store.messages(conversation_id)
        ]

    @app.post("/api/conversations/{conversation_id}/messages", status_code=202)
    async def send(conversation_id: uuid.UUID, body: NewMessage) -> dict[str, str]:
        if await store.conversation(conversation_id) is None:
            raise HTTPException(404, "No such conversation.")
        await store.add_message(conversation_id, "user", body.content)
        job_id = await queue.enqueue(str(conversation_id))
        return {"job_id": job_id}

    @app.get("/api/jobs/{job_id}/events")
    async def events(job_id: str, request: Request) -> StreamingResponse:
        if not job_id.isalnum():
            raise HTTPException(400, "Bad job id.")

        async def stream() -> AsyncIterator[str]:
            async for event in queue.events(job_id):
                if await request.is_disconnected():
                    return
                if event["kind"] == "ping":
                    yield ": ping\n\n"
                else:
                    yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    @app.post("/api/jobs/{job_id}/stop", status_code=202)
    async def stop(job_id: str) -> dict[str, str]:
        if not job_id.isalnum():
            raise HTTPException(400, "Bad job id.")
        await queue.request_stop(job_id)
        return {"job_id": job_id}

    @app.get("/api/queue")
    async def queue_status() -> dict[str, int]:
        return await queue.status()

    @app.get("/api/live")
    async def live() -> list[dict[str, Any]]:
        return [
            {
                "id": e.id,
                "kind": e.kind,
                "data": e.data,
                "created_at": e.created_at.isoformat() if e.created_at else None,
                "action": e.action,
                "routed_by": e.routed_by,
                "confidence": e.confidence,
                "reason": e.reason,
            }
            for e in await store.timeline()
        ]

    @app.get("/api/memories")
    async def memories(q: str = "") -> list[dict[str, Any]]:
        if q.strip():
            hits = await store.search_memories(await embedder.embed(q), 50)
            return [memory_json(m, d) for m, d in hits]
        return [memory_json(m) for m in await store.memories()]

    @app.post("/api/memories", status_code=201)
    async def add_memory(body: NewMemory) -> dict[str, Any]:
        embedding = await embedder.embed(body.content)
        return memory_json(await store.add_memory(body.content, embedding, "manual", body.tags))

    @app.delete("/api/memories/{memory_id}", status_code=204)
    async def delete_memory(memory_id: int) -> None:
        if not await store.delete_memory(memory_id):
            raise HTTPException(404, "No such memory.")

    @app.get("/api/wiki")
    async def wiki_pages() -> list[WikiPageSummary]:
        if not wiki_enabled:
            return []
        if files is None:
            raise HTTPException(503, "The files service is not configured.")
        try:
            entries = await files.wiki_summary()
        except Exception as ex:
            raise map_files_error(ex) from ex
        return [
            WikiPageSummary(
                chars=entry.chars,
                name=entry.name,
                title=entry.title,
                updated_at=entry.updated_at,
            )
            for entry in entries
        ]

    @app.get("/api/wiki/{name}")
    async def wiki_page(name: str) -> WikiPageDetail:
        if not wiki_enabled or not PAGE_NAME.fullmatch(name):
            raise HTTPException(404, "No such wiki page.")
        if files is None:
            raise HTTPException(503, "The files service is not configured.")
        filename = f"{name}.md"
        try:
            raw = await files.raw(WIKI_HUB, filename)
            history = await files.log(WIKI_HUB, filename, limit=1)
        except FileNotFoundError_ as ex:
            raise HTTPException(404, "No such wiki page.") from ex
        except Exception as ex:
            raise map_files_error(ex) from ex
        text = raw.content.decode("utf-8", errors="replace")
        return WikiPageDetail(
            content=text,
            name=name,
            title=page_title(name, text),
            updated_at=history[0].time,
        )

    @asynccontextmanager
    async def nango_errors() -> AsyncGenerator[None]:
        if not nango.enabled:
            raise HTTPException(503, "Nango is not configured.")
        try:
            yield
        except httpx.HTTPError as ex:
            raise HTTPException(502, f"Nango: {ex}") from ex

    @app.get("/api/connections")
    async def connections() -> dict[str, Any]:
        async with nango_errors():
            return {
                "integrations": await nango.integrations(),
                "connections": await nango.connections(),
            }

    @app.post("/api/connections/session")
    async def connect_session() -> dict[str, str]:
        async with nango_errors():
            return {"token": await nango.connect_session()}

    @app.delete("/api/connections/{provider_config_key}/{connection_id}", status_code=204)
    async def disconnect(provider_config_key: str, connection_id: str) -> None:
        async with nango_errors():
            await nango.delete_connection(connection_id, provider_config_key)

    for router in routers:
        app.include_router(router)

    app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")
    return app


def create_production_app() -> FastAPI:
    """uvicorn factory: wires Postgres, Redis, Bedrock, Nango, workflows and the files sidecar."""
    from dash.artifacts.api import create_router as create_artifacts_router
    from dash.artifacts.db import ArtifactStore
    from dash.files.api import create_router as create_files_router
    from dash.github import GitHubApi, GitHubStore, create_router
    from dash.inbox.api import create_router as create_inbox_router
    from dash.inbox.db import InboxStore
    from dash.memory import Bedrock
    from dash.routines.api import create_router as create_routines_router
    from dash.routines.builtin import builtin_specs
    from dash.routines.db import RoutineStore
    from dash.routines.models import RoutineLimits
    from dash.sources.api import create_router as create_sources_router
    from dash.sources.db import SourceStore
    from dash.webhook import create_router as create_webhook_router
    from dash.workflows.api import create_router as create_workflows_router
    from dash.workflows.db import WorkflowStore

    telemetry.setup("dash-api")
    settings = Settings.from_env()
    store = Store.from_url(settings.database_url)
    queue = Queue.from_url(settings.redis_url)
    nango = Nango(settings.nango_url, settings.nango_secret_key)
    catalog = Catalog.parse(settings.workspace_catalog)
    models = ModelCatalog.parse(settings.agent_models)
    workflows = WorkflowStore(store.sessions)
    routines = RoutineStore(store.sessions)
    tasks = TaskStore(store.sessions)
    files = (
        FilesClient(settings.files_url, max_bytes=settings.files_max_bytes)
        if settings.files_url
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        if files is not None:
            await files.close()
        await store.close()
        await queue.close()
        await nango.close()

    return create_app(
        store=store,
        queue=queue,
        embedder=Bedrock(settings.embed_model, settings.extract_model),
        nango=nango,
        catalog=catalog,
        models=models,
        files=files,
        tasks=tasks,
        wiki_enabled=settings.wiki_enabled,
        allow_skip=settings.agent_allow_skip,
        public={
            "nango_host": settings.nango_public_url or settings.nango_url,
            "nango_connect_url": settings.nango_connect_url,
        },
        routers=[
            create_router(
                store=GitHubStore(store.sessions),
                api=GitHubApi(),
                public_url=settings.public_url,
            ),
            create_sources_router(
                store=SourceStore(store.sessions), configured=settings.scrape_sources
            ),
            create_routines_router(
                store=routines,
                queue=queue,
                limits=RoutineLimits(
                    agent_floor_minutes=settings.routine_agent_floor_minutes,
                    agent_max=settings.routine_agent_max,
                    timezone=settings.routine_timezone,
                ),
                builtins=builtin_specs(settings.scrape_schedule, settings.dream_schedule),
            ),
            create_workflows_router(
                workflows=workflows,
                routines=routines,
                store=store,
                queue=queue,
                tasks=tasks,
                catalog=catalog,
                models=models,
            ),
            create_webhook_router(
                store=store,
                queue=queue,
                workflows=workflows,
                secret=settings.webhook_secret,
                models={choice.id for choice in models.choices},
                catalog=catalog,
            ),
            create_inbox_router(store=InboxStore(store.sessions), queue=queue),
            create_files_router(files=files, max_bytes=settings.files_max_bytes, catalog=catalog),
            create_artifacts_router(store=ArtifactStore(store.sessions), files=files, queue=queue),
        ],
        lifespan=lifespan,
    )
