"""Public `/api/files` HTTP router backed by the read-only files sidecar."""

import re
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import RedirectResponse

from dash.catalog import Catalog
from dash.files import (
    DEFAULT_FILES_MAX_BYTES,
    MAX_LOG_COMMITS,
    PREVIEW_HEADERS,
    RAW_HEADERS,
    FileBadRequestError,
    FileNotFoundError_,
    FilesUnavailableError,
    FileTooLargeError,
    FileUnsupportedTypeError,
    HubInfo,
    LogEntry,
    RawFile,
    TreeResponse,
    media_info,
    safe_download_filename,
    validate_path,
    validate_rev,
)
from dash.files.client import FilesBackend


def raw_file_response(raw: RawFile, *, force_attachment: bool = False) -> Response:
    """Build a hardened `/raw` HTTP response using the path's extension allowlist."""
    info = media_info(raw.path)
    headers = dict(RAW_HEADERS)
    if force_attachment or info.attachment_on_raw:
        filename = safe_download_filename(raw.path)
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(content=raw.content, media_type=info.content_type, headers=headers)


def preview_file_response(raw: RawFile) -> Response:
    """Build a hardened sandboxed `/preview` response for HTML/SVG, or raise 415."""
    info = media_info(raw.path)
    if not info.previewable:
        raise HTTPException(415, f"Preview is only supported for HTML and SVG files: {raw.path}.")
    return Response(content=raw.content, media_type=info.content_type, headers=PREVIEW_HEADERS)


def map_files_error(ex: Exception) -> HTTPException:
    """Convert a FilesError into the corresponding FastAPI HTTPException."""
    if isinstance(ex, FileBadRequestError):
        return HTTPException(400, str(ex))
    if isinstance(ex, FileNotFoundError_):
        return HTTPException(404, str(ex))
    if isinstance(ex, FileTooLargeError):
        return HTTPException(413, str(ex))
    if isinstance(ex, FileUnsupportedTypeError):
        return HTTPException(415, str(ex))
    if isinstance(ex, FilesUnavailableError):
        return HTTPException(503, str(ex))
    return HTTPException(500, str(ex))


def create_router(
    *,
    files: FilesBackend | None,
    max_bytes: int = DEFAULT_FILES_MAX_BYTES,
    catalog: Catalog | None = None,
) -> APIRouter:
    """Return the `/api/files` router reading hubs through the given backend."""
    router = APIRouter(prefix="/api/files", tags=["files"])

    def require_files() -> FilesBackend:
        if files is None:
            raise HTTPException(503, "The files service is not configured.")
        return files

    @router.get("")
    async def list_hubs() -> list[HubInfo]:
        backend = require_files()
        try:
            return await backend.list_hubs()
        except Exception as ex:
            raise map_files_error(ex) from ex

    @router.get("/{hub}/tree")
    async def tree(hub: str, path: str = "", rev: str = "main") -> TreeResponse:
        backend = require_files()
        try:
            clean_path = validate_path(path, allow_empty=True)
            clean_rev = validate_rev(rev)
            return await backend.tree(hub, path=clean_path, rev=clean_rev)
        except Exception as ex:
            raise map_files_error(ex) from ex

    @router.get("/{hub}/raw")
    async def raw(hub: str, path: str, rev: str = "main") -> Response:
        backend = require_files()
        try:
            clean_path = validate_path(path)
            clean_rev = validate_rev(rev)
            item = await backend.raw(hub, path=clean_path, rev=clean_rev)
            if item.size > max_bytes:
                raise FileTooLargeError(f"File exceeds {max_bytes} bytes.")
        except Exception as ex:
            raise map_files_error(ex) from ex
        return raw_file_response(item)

    @router.get("/{hub}/preview")
    async def preview(hub: str, path: str, rev: str = "main") -> Response:
        backend = require_files()
        try:
            clean_path = validate_path(path)
            clean_rev = validate_rev(rev)
            if not media_info(clean_path).previewable:
                raise FileUnsupportedTypeError(
                    f"Preview is only supported for HTML and SVG files: {clean_path}."
                )
            item = await backend.raw(hub, path=clean_path, rev=clean_rev)
            if item.size > max_bytes:
                raise FileTooLargeError(f"File exceeds {max_bytes} bytes.")
        except Exception as ex:
            raise map_files_error(ex) from ex
        return preview_file_response(item)

    @router.get("/{hub}/original")
    async def original(hub: str, path: str, rev: str = "main") -> RedirectResponse:
        backend = require_files()
        entry = catalog.hub(hub) if catalog is not None else None
        if entry is None or entry.upstream is None:
            raise HTTPException(404, "This hub has no Gitea upstream.")
        try:
            clean_path = validate_path(path)
            commit = await backend.original_commit(hub, clean_path, validate_rev(rev))
            if not re.fullmatch(r"[a-f0-9]{40}", commit):
                raise FilesUnavailableError("The files service returned an invalid commit.")
        except Exception as ex:
            raise map_files_error(ex) from ex
        base = str(entry.upstream.web_url).rstrip("/")
        url = f"{base}/media/commit/{commit}/{quote(clean_path)}"
        return RedirectResponse(
            url, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        )

    @router.get("/{hub}/log")
    async def log(
        hub: str,
        path: str,
        limit: Annotated[int, Query(ge=1, le=MAX_LOG_COMMITS)] = MAX_LOG_COMMITS,
    ) -> list[LogEntry]:
        backend = require_files()
        try:
            clean_path = validate_path(path)
            return await backend.log(hub, path=clean_path, limit=limit)
        except Exception as ex:
            raise map_files_error(ex) from ex

    @router.get("/{hub}/diff")
    async def diff(
        hub: str,
        path: str,
        from_rev: Annotated[str, Query(alias="from")],
        to_rev: Annotated[str, Query(alias="to")],
    ) -> dict[str, Any]:
        backend = require_files()
        try:
            clean_path = validate_path(path)
            if not media_info(clean_path).is_text:
                raise FileUnsupportedTypeError(
                    f"Diff is only supported for text files: {clean_path}."
                )
            clean_from = validate_rev(from_rev)
            clean_to = validate_rev(to_rev)
            patch = await backend.diff(hub, path=clean_path, from_rev=clean_from, to_rev=clean_to)
        except Exception as ex:
            raise map_files_error(ex) from ex
        return {"diff": patch, "from": clean_from, "path": clean_path, "to": clean_to}

    return router
