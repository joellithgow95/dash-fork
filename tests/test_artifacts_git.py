import asyncio
import json
import uuid
from pathlib import Path
from typing import cast

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.function import DeltaToolCall

from dash.agent.tools import artifact_tools, inbox_tools
from dash.agent.workspace import Profile
from dash.artifacts import ArtifactKind
from dash.artifacts.api import create_router as create_artifacts_router
from dash.artifacts.db import ArtifactStore
from dash.artifacts.git import ArtifactGitError, ArtifactWriter
from dash.artifacts.models import ArtifactEdit, PatchError
from dash.artifacts.service import ArtifactService
from dash.catalog import Catalog
from dash.db import Store
from dash.files import PREVIEW_CSP
from dash.files.service import GitReader, allowed_hubs
from dash.inbox.db import InboxStore
from dash.nango import Nango
from dash.queue import Job, Queue
from dash.web import create_app
from dash.worker import Worker
from tests.fakes import (
    Chunk,
    FakeArtifactStore,
    FakeEmbedder,
    FakeExtractor,
    FakeInboxStore,
    FakeStore,
    ScriptedModel,
)
from tests.test_wiki_hub import LocalSandbox


async def make_artifact_stack(
    tmp_path: Path, *, max_bytes: int = 10_000_000
) -> tuple[LocalSandbox, FakeArtifactStore, GitReader, ArtifactService]:
    sandbox = LocalSandbox(tmp_path)
    writer = ArtifactWriter(sandbox, max_bytes=max_bytes, roots=sandbox.roots)
    await writer.ensure_hub()
    reader = GitReader(tmp_path / "hubs", allowed_hubs(Catalog()), max_bytes=max_bytes)
    store = FakeArtifactStore()
    service = ArtifactService(cast("ArtifactStore", store), writer, files=reader)
    return sandbox, store, reader, service


async def test_inline_create_edits_noop_rollback_and_delete_preserve_history(
    tmp_path: Path,
) -> None:
    _sandbox, store, reader, service = await make_artifact_stack(tmp_path)
    conv_id = uuid.uuid4()

    row, _rev1, v1 = await service.create_inline(
        title="Q4 Plan",
        content="# Q4 Plan\n\nStep 1: ship files in git.\n",
        kind=ArtifactKind.MARKDOWN,
        summary="Initial draft",
        conversation_id=conv_id,
    )
    assert (v1, row.hub, row.current_version) == (1, "artifacts", 1)
    assert row.path == f"{row.id}/q4-plan.md"

    edited = await service.update_edits(
        row.id,
        edits=[ArtifactEdit(old="Step 1: ship files in git.", new="Step 1: ship v2/files.")],
        summary="Clarify milestone",
        conversation_id=conv_id,
    )
    assert edited is not None
    assert edited[2] == 2

    noop = await service.update_inline(
        row.id,
        content="# Q4 Plan\n\nStep 1: ship v2/files.\n",
        summary="No actual change",
    )
    assert noop is not None
    assert noop[2] == 2

    rolled = await service.rollback(row.id, 1)
    assert rolled is not None
    assert rolled[2] == 3
    detail = await service.read_detail(rolled[0])
    assert detail is not None
    assert "ship files in git" in detail.content
    assert [v.version for v in detail.versions] == [3, 2, 1]
    assert detail.versions[-1].conversation_id == str(conv_id)

    with pytest.raises(PatchError):
        await service.update_edits(row.id, edits=[ArtifactEdit(old="missing", new="x")])

    assert await service.delete(row.id) is True
    assert await store.get(row.id) is None
    log = await reader.log("artifacts", row.path)
    assert [entry.status for entry in log] == ["deleted", "modified", "modified", "added"]


async def test_binary_workspace_publish_oversized_and_traversal_refusal(tmp_path: Path) -> None:
    _sandbox, _store, reader, service = await make_artifact_stack(tmp_path, max_bytes=1024)
    session = str(uuid.uuid4())
    session_dir = tmp_path / "sessions" / session
    session_dir.mkdir(parents=True)
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x01\x02\x03binary"
    pdf_bytes = b"%PDF-1.4\n\x00binary-pdf"
    (session_dir / "render.png").write_bytes(png_bytes)
    (session_dir / "guide.pdf").write_bytes(pdf_bytes)
    (session_dir / "huge.bin").write_bytes(b"a" * 2048)

    png_row, _, v1 = await service.create_from_workspace(
        title="Toolhead render",
        session=session,
        profile=Profile(github=False),
        workspace_path="render.png",
    )
    assert (png_row.kind, v1, png_row.path) == ("image", 1, f"{png_row.id}/render.png")
    assert (await reader.raw("artifacts", png_row.path)).content == png_bytes

    pdf_row, _, _ = await service.create_from_workspace(
        title="Spec PDF",
        session=session,
        profile=Profile(github=False),
        workspace_path="guide.pdf",
    )
    assert pdf_row.kind == "pdf"
    assert (await reader.raw("artifacts", pdf_row.path)).content == pdf_bytes

    with pytest.raises(ArtifactGitError, match="too large"):
        await service.create_from_workspace(
            title="Too big",
            session=session,
            profile=Profile(github=False),
            workspace_path="huge.bin",
        )

    with pytest.raises(ArtifactGitError, match=r"\.\."):
        await service.create_from_workspace(
            title="Escape",
            session=session,
            profile=Profile(github=False),
            workspace_path="../other/secret.txt",
        )


async def test_api_writes_go_through_worker_queue_and_preview_is_isolated(tmp_path: Path) -> None:
    _sandbox, artifact_store, reader, service = await make_artifact_stack(tmp_path)
    store, inbox = FakeStore(), FakeInboxStore()
    server = fakeredis.FakeServer()
    api_queue = Queue(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
    worker_queue = Queue(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
    await worker_queue.ensure_group()
    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=worker_queue,
        agent=ScriptedModel(["ok"]).engine(),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        artifacts=service,
    )
    app = create_app(
        store=cast("Store", store),
        queue=api_queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        files=reader,
        routers=[
            create_artifacts_router(
                store=cast("ArtifactStore", artifact_store),
                files=reader,
                queue=api_queue,
                write_timeout_seconds=2.0,
            )
        ],
    )
    stop = asyncio.Event()

    async def pump() -> None:
        while not stop.is_set():
            job = await worker_queue.claim(worker.name, block_ms=1)
            if job is not None:
                await worker.process(job)
            else:
                await asyncio.sleep(0.01)

    runner = asyncio.create_task(pump())
    try:
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://dash.test"
            ) as client,
        ):
            created = await client.post(
                "/api/artifacts",
                json={
                    "title": "Demo App",
                    "kind": "html",
                    "content": "<h1>Demo</h1><script>1</script>",
                },
            )
            assert created.status_code == 201
            art_id = created.json()["id"]
            assert created.json()["current_version"] == 1

            raw = await client.get(f"/api/artifacts/{art_id}/raw")
            assert raw.status_code == 200
            assert raw.headers["content-disposition"].startswith("attachment;")
            assert raw.headers["x-content-type-options"] == "nosniff"

            preview = await client.get(f"/api/artifacts/{art_id}/preview")
            assert preview.status_code == 200
            assert preview.headers["content-security-policy"] == PREVIEW_CSP

            v2 = await client.post(
                f"/api/artifacts/{art_id}/versions",
                json={"content": "<h1>Demo v2</h1>", "summary": "v2"},
            )
            assert v2.status_code == 201
            assert v2.json()["current_version"] == 2

            rb = await client.post(
                f"/api/artifacts/{art_id}/rollback",
                json={"version": 1},
            )
            assert rb.status_code == 201
            assert rb.json()["current_version"] == 3
            assert "<h1>Demo</h1>" in rb.json()["content"]

            deleted = await client.delete(f"/api/artifacts/{art_id}")
            assert deleted.status_code == 204
            missing = await client.get(f"/api/artifacts/{art_id}")
            assert missing.status_code == 404
    finally:
        stop.set()
        await runner


def test_api_returns_503_without_files_and_504_on_write_timeout(tmp_path: Path) -> None:
    artifact_store = FakeArtifactStore()
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    no_files_app = create_app(
        store=cast("Store", FakeStore()),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        files=None,
        routers=[
            create_artifacts_router(
                store=cast("ArtifactStore", artifact_store), files=None, queue=queue
            )
        ],
    )
    assert TestClient(no_files_app).get("/api/artifacts").status_code == 503

    reader = GitReader(tmp_path, allowed_hubs(Catalog()))
    timeout_app = create_app(
        store=cast("Store", FakeStore()),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        files=reader,
        routers=[
            create_artifacts_router(
                store=cast("ArtifactStore", artifact_store),
                files=reader,
                queue=queue,
                write_timeout_seconds=0.1,
            )
        ],
    )
    res = TestClient(timeout_app).post(
        "/api/artifacts", json={"title": "Slow", "kind": "markdown", "content": "# Slow"}
    )
    assert res.status_code == 504


async def test_agent_tools_emit_artifact_event_and_link_inbox_message(tmp_path: Path) -> None:
    _sandbox, artifact_store, _reader, service = await make_artifact_stack(tmp_path)
    store, inbox = FakeStore(), FakeInboxStore()
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    model = ScriptedModel(
        [
            {
                0: DeltaToolCall(
                    name="create_artifact",
                    json_args=json.dumps({"title": "Notes", "content": "# Notes\nHello."}),
                    tool_call_id="a1",
                )
            }
        ],
        ["Created."],
    )
    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=queue,
        agent=model.engine(
            [
                artifact_tools(service),
                inbox_tools(cast("InboxStore", inbox), cast("ArtifactStore", artifact_store)),
            ]
        ),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        artifacts=service,
    )
    conv = await store.create_conversation()
    await store.add_message(conv.id, "user", "Write notes")

    await worker.handle(Job("1-0", "j1", str(conv.id)))

    events = [event async for event in queue.events("j1")]
    artifact_events = [e for e in events if e["kind"] == "artifact"]
    assert len(artifact_events) == 1
    created_id = artifact_events[0]["id"]
    assert (artifact_events[0]["action"], artifact_events[0]["version"]) == ("created", 1)

    await store.add_message(conv.id, "user", "Link it")
    follow_up: list[list[Chunk]] = [
        [
            {
                0: DeltaToolCall(
                    name="leave_message",
                    json_args=json.dumps(
                        {"title": "Read this", "body": "See artifact", "artifact_id": created_id}
                    ),
                    tool_call_id="m1",
                )
            }
        ],
        ["Left it."],
    ]
    model.responses = follow_up
    await worker.handle(Job("2-0", "j2", str(conv.id)))

    assert created_id in (model.infos[-1].instructions or "")
    assert inbox.rows[0].data["artifact_id"] == created_id
