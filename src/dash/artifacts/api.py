"""HTTP endpoints for listing, reading, downloading, previewing and queuing writes to artifacts."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response

from dash.artifacts import ARTIFACT_ID, DEFAULT_LIMIT, MAX_LIMIT, ArtifactKind
from dash.artifacts.db import ArtifactStore
from dash.artifacts.models import (
    ArtifactDetail,
    ArtifactSummary,
    ArtifactUpdate,
    ArtifactVersionMeta,
    ArtifactVersionOut,
    NewArtifact,
    NewVersion,
    RollbackRequest,
)
from dash.artifacts.service import version_entry
from dash.files import FileNotFoundError_, LogEntry
from dash.files.api import map_files_error, preview_file_response, raw_file_response
from dash.files.client import FilesBackend
from dash.queue import ARTIFACT_WRITE_WAIT_SECONDS, Queue


def _valid_id(artifact_id: str) -> None:
    """Raise 404 if the given artifact id does not match the allowed format."""
    if not ARTIFACT_ID.fullmatch(artifact_id):
        raise HTTPException(404, "No such artifact.")


def create_router(
    *,
    store: ArtifactStore,
    files: FilesBackend | None,
    queue: Queue,
    write_timeout_seconds: float = ARTIFACT_WRITE_WAIT_SECONDS,
) -> APIRouter:
    """Return the `/api/artifacts` router backed by metadata, `dash files` and the queue."""
    router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])

    def require_files() -> FilesBackend:
        if files is None:
            raise HTTPException(503, "The files service is not configured.")
        return files

    async def load_history(hub: str, path: str) -> list[LogEntry]:
        backend = require_files()
        try:
            return await backend.log(hub, path)
        except Exception as ex:
            raise map_files_error(ex) from ex

    async def load_detail(artifact_id: str, version: int | None = None) -> ArtifactDetail:
        backend = require_files()
        row = await store.get(artifact_id)
        if row is None:
            raise HTTPException(404, "No such artifact.")
        history = await load_history(row.hub, row.path)
        selected = version_entry(history, version)
        if selected is None or selected.status == "deleted":
            raise HTTPException(404, "No such artifact version.")
        try:
            raw = await backend.raw(row.hub, row.path, rev=selected.rev)
        except Exception as ex:
            raise map_files_error(ex) from ex
        return ArtifactDetail.from_parts(row, selected, raw, history)

    async def enqueue_and_wait(payload: dict[str, Any]) -> dict[str, Any]:
        require_files()
        job_id = await queue.enqueue_artifact_write(payload)
        try:
            outcome = await queue.wait_for_job(job_id, wait_seconds=write_timeout_seconds)
        except TimeoutError as ex:
            raise HTTPException(
                504, "Artifact write timed out waiting for the worker; it may still complete."
            ) from ex
        if outcome["kind"] == "error":
            status = int(outcome.get("status", 500))
            raise HTTPException(status, str(outcome.get("message", "Artifact write failed.")))
        return outcome

    @router.get("")
    async def list_artifacts(
        conversation_id: uuid.UUID | None = None,
        kind: ArtifactKind | None = None,
        q: str | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    ) -> list[ArtifactSummary]:
        require_files()
        rows = await store.list(
            conversation_id=conversation_id,
            kind=kind,
            query=q,
            limit=limit,
        )
        return [ArtifactSummary.from_row(row) for row in rows]

    @router.post("", status_code=201)
    async def create_artifact(body: NewArtifact) -> ArtifactDetail:
        conv_id: str | None = None
        if body.conversation_id is not None:
            try:
                conv_id = str(uuid.UUID(body.conversation_id))
            except ValueError as ex:
                raise HTTPException(422, "Invalid conversation_id.") from ex
        outcome = await enqueue_and_wait(
            {
                "action": "create",
                "content": body.content,
                "conversation_id": conv_id,
                "kind": body.kind.value,
                "language": body.language.strip() if body.language else None,
                "summary": body.summary.strip(),
                "title": body.title.strip(),
            }
        )
        return await load_detail(str(outcome["artifact_id"]))

    @router.get("/{artifact_id}")
    async def get_artifact(
        artifact_id: str, version: Annotated[int | None, Query(ge=1)] = None
    ) -> ArtifactDetail:
        _valid_id(artifact_id)
        return await load_detail(artifact_id, version)

    @router.patch("/{artifact_id}")
    async def update_artifact(artifact_id: str, body: ArtifactUpdate) -> ArtifactSummary:
        _valid_id(artifact_id)
        require_files()
        updated = await store.update_title(artifact_id, body.title.strip())
        if updated is None:
            raise HTTPException(404, "No such artifact.")
        return ArtifactSummary.from_row(updated)

    @router.delete("/{artifact_id}", status_code=204)
    async def delete_artifact(artifact_id: str) -> None:
        _valid_id(artifact_id)
        require_files()
        if await store.get(artifact_id) is None:
            raise HTTPException(404, "No such artifact.")
        await enqueue_and_wait({"action": "delete", "artifact_id": artifact_id})

    @router.get("/{artifact_id}/versions")
    async def list_versions(artifact_id: str) -> list[ArtifactVersionMeta]:
        _valid_id(artifact_id)
        require_files()
        row = await store.get(artifact_id)
        if row is None:
            raise HTTPException(404, "No such artifact.")
        return [
            ArtifactVersionMeta.from_log(entry) for entry in await load_history(row.hub, row.path)
        ]

    @router.get("/{artifact_id}/versions/{version}")
    async def get_version(artifact_id: str, version: int) -> ArtifactVersionOut:
        _valid_id(artifact_id)
        backend = require_files()
        if version < 1:
            raise HTTPException(404, "No such version.")
        row = await store.get(artifact_id)
        if row is None:
            raise HTTPException(404, "No such artifact.")
        history = await load_history(row.hub, row.path)
        selected = version_entry(history, version)
        if selected is None or selected.status == "deleted":
            raise HTTPException(404, "No such version.")
        try:
            raw = await backend.raw(row.hub, row.path, rev=selected.rev)
        except Exception as ex:
            raise map_files_error(ex) from ex
        return ArtifactVersionOut.from_raw(selected, raw, ArtifactKind(row.kind))

    @router.post("/{artifact_id}/versions", status_code=201)
    async def add_version(artifact_id: str, body: NewVersion) -> ArtifactDetail:
        _valid_id(artifact_id)
        require_files()
        if await store.get(artifact_id) is None:
            raise HTTPException(404, "No such artifact.")
        await enqueue_and_wait(
            {
                "action": "update",
                "artifact_id": artifact_id,
                "content": body.content,
                "summary": body.summary.strip(),
                "title": body.title.strip() if body.title is not None else None,
            }
        )
        return await load_detail(artifact_id)

    @router.post("/{artifact_id}/rollback", status_code=201)
    async def rollback(artifact_id: str, body: RollbackRequest) -> ArtifactDetail:
        _valid_id(artifact_id)
        require_files()
        row = await store.get(artifact_id)
        if row is None:
            raise HTTPException(404, "No such artifact.")
        history = await load_history(row.hub, row.path)
        if version_entry(history, body.version) is None:
            raise HTTPException(404, "No such version.")
        await enqueue_and_wait(
            {
                "action": "rollback",
                "artifact_id": artifact_id,
                "version": body.version,
            }
        )
        return await load_detail(artifact_id)

    async def load_raw_for_artifact(artifact_id: str, version: int | None):
        _valid_id(artifact_id)
        backend = require_files()
        row = await store.get(artifact_id)
        if row is None:
            raise HTTPException(404, "No such artifact.")
        try:
            history = await backend.log(row.hub, row.path)
        except FileNotFoundError_ as ex:
            raise HTTPException(404, "No such artifact.") from ex
        except Exception as ex:
            raise map_files_error(ex) from ex
        selected = version_entry(history, version)
        if selected is None or selected.status == "deleted":
            raise HTTPException(404, "No such artifact version.")
        try:
            return await backend.raw(row.hub, row.path, rev=selected.rev)
        except Exception as ex:
            raise map_files_error(ex) from ex

    @router.get("/{artifact_id}/raw")
    async def raw(artifact_id: str, version: Annotated[int | None, Query(ge=1)] = None) -> Response:
        item = await load_raw_for_artifact(artifact_id, version)
        return raw_file_response(item)

    @router.get("/{artifact_id}/preview")
    async def preview(
        artifact_id: str, version: Annotated[int | None, Query(ge=1)] = None
    ) -> Response:
        item = await load_raw_for_artifact(artifact_id, version)
        return preview_file_response(item)

    return router
