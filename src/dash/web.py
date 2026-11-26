import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dash.config import Settings
from dash.db import Conversation, Memory, Store
from dash.memory import Embedder
from dash.model_catalog import DEFAULT_MODEL, ModelCatalog
from dash.modes import DEFAULT_MODE, Mode
from dash.nango import Nango
from dash.origin import Origin
from dash.queue import Queue

STATIC = Path(__file__).parent / "static"
DEFAULT_CONVERSATIONS = 50
MAX_CONVERSATIONS = 200


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)


class ModeChange(BaseModel):
    mode: Mode


class ModelChange(BaseModel):
    model: str


class NewMemory(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    tags: list[str] = Field(default_factory=list[str])


def conversation_json(conversation: Conversation) -> dict[str, Any]:
    return {
        "id": str(conversation.id),
        "title": conversation.title,
        "mode": conversation.mode,
        "model": conversation.model,
        "origin": conversation.origin,
        "updated_at": conversation.updated_at.isoformat(),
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
    models: ModelCatalog | None = None,
    public: dict[str, str] | None = None,
    routers: Sequence[APIRouter] = (),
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
    @app.get("/apps")
    @app.get("/data")
    @app.get("/live")
    @app.get("/inbox")
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/config")
    async def config() -> dict[str, Any]:
        return {"nango": nango.enabled, "allow_skip": allow_skip, **(public or {})}

    @app.get("/api/conversations")
    async def conversations(
        origin: Annotated[list[Origin] | None, Query()] = None,
        q: str | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_CONVERSATIONS)] = DEFAULT_CONVERSATIONS,
    ) -> list[dict[str, Any]]:
        rows = await store.conversations(limit, origins=origin or (), query=q)
        return [conversation_json(c) for c in rows]

    @app.post("/api/conversations", status_code=201)
    async def create_conversation() -> dict[str, Any]:
        conversation = await store.create_conversation()
        return {
            "id": str(conversation.id),
            "title": conversation.title,
            "mode": conversation.mode,
            "model": conversation.model,
            "origin": conversation.origin,
        }

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return conversation_json(conversation)

    @app.put("/api/conversations/{conversation_id}/mode")
    async def set_mode(conversation_id: uuid.UUID, body: ModeChange) -> dict[str, Any]:
        if body.mode == Mode.DANGEROUSLY_SKIP and not allow_skip:
            raise HTTPException(422, "dangerously_skip is disabled by AGENT_ALLOW_SKIP.")
        conversation = await store.set_conversation_mode(conversation_id, body.mode)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        return conversation_json(conversation)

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
        return conversation_json(conversation)

    @app.post("/api/conversations/{conversation_id}/plan/approve")
    async def approve_plan(conversation_id: uuid.UUID) -> dict[str, Any]:
        conversation = await store.conversation(conversation_id)
        if conversation is None:
            raise HTTPException(404, "No such conversation.")
        if conversation.mode != Mode.PLAN:
            raise HTTPException(409, "The conversation is not in plan mode.")
        approved = await store.set_conversation_mode(conversation_id, DEFAULT_MODE)
        return conversation_json(approved or conversation)

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    async def delete_conversation(conversation_id: uuid.UUID) -> None:
        if not await store.delete_conversation(conversation_id):
            raise HTTPException(404, "No such conversation.")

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

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def create_production_app() -> FastAPI:
    """uvicorn factory: wires real Postgres, Redis, Bedrock and Nango from the environment."""
    from dash.github import GitHubApi, GitHubStore, create_router
    from dash.inbox.api import create_router as create_inbox_router
    from dash.inbox.db import InboxStore
    from dash.memory import Bedrock
    from dash.sources.api import create_router as create_sources_router
    from dash.sources.db import SourceStore
    from dash.webhook import create_router as create_webhook_router

    settings = Settings.from_env()
    store = Store.from_url(settings.database_url)
    queue = Queue.from_url(settings.redis_url)
    nango = Nango(settings.nango_url, settings.nango_secret_key)
    models = ModelCatalog.parse(settings.agent_models)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        await store.close()
        await queue.close()
        await nango.close()

    return create_app(
        store=store,
        queue=queue,
        embedder=Bedrock(settings.embed_model, settings.extract_model),
        nango=nango,
        models=models,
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
            create_webhook_router(store=store, queue=queue, secret=settings.webhook_secret),
            create_inbox_router(store=InboxStore(store.sessions), queue=queue),
        ],
        lifespan=lifespan,
    )
