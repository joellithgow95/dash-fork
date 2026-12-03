"""Async HTTP client and backend protocol for talking to the `dash files` sidecar."""

from typing import Protocol

import httpx

from dash.files import (
    DEFAULT_FILES_MAX_BYTES,
    MAX_LOG_COMMITS,
    FileBadRequestError,
    FileNotFoundError_,
    FilesUnavailableError,
    FileTooLargeError,
    FileUnsupportedTypeError,
    HubInfo,
    LogEntry,
    RawFile,
    TreeResponse,
    WikiSummaryEntry,
    media_info,
)


class FilesBackend(Protocol):
    """Read-only interface to bare hubs, implemented by `GitReader` and `FilesClient`."""

    async def list_hubs(self) -> list[HubInfo]: ...

    async def tree(self, hub: str, path: str = "", rev: str = "main") -> TreeResponse: ...

    async def raw(self, hub: str, path: str, rev: str = "main") -> RawFile: ...

    async def log(self, hub: str, path: str, *, limit: int = MAX_LOG_COMMITS) -> list[LogEntry]: ...

    async def diff(self, hub: str, path: str, from_rev: str, to_rev: str) -> str: ...

    async def wiki_summary(self) -> list[WikiSummaryEntry]: ...

    async def original_commit(self, hub: str, path: str, rev: str) -> str: ...


def _raise_status(response: httpx.Response) -> None:
    """Translate an error response from `dash files` into a typed FilesError."""
    if response.status_code < 400:
        return
    try:
        detail = str(response.json().get("detail", response.text))
    except ValueError:
        detail = response.text or f"Files service returned {response.status_code}."
    if response.status_code == 400:
        raise FileBadRequestError(detail)
    if response.status_code == 404:
        raise FileNotFoundError_(detail)
    if response.status_code == 413:
        raise FileTooLargeError(detail)
    if response.status_code == 415:
        raise FileUnsupportedTypeError(detail)
    raise FilesUnavailableError(detail)


class FilesClient:
    """Async HTTP client for `dash files`."""

    def __init__(
        self,
        base_url: str,
        *,
        max_bytes: int = DEFAULT_FILES_MAX_BYTES,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_bytes = max_bytes
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=30.0,
            transport=transport,
        )

    async def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, str | int] | None = None) -> httpx.Response:
        try:
            response = await self._client.get(path, params=params)
        except httpx.HTTPError as ex:
            raise FilesUnavailableError(f"Files service unreachable: {ex}") from ex
        _raise_status(response)
        return response

    async def list_hubs(self) -> list[HubInfo]:
        """Return every hub known to the files service."""
        response = await self._get("/hubs")
        return [HubInfo.model_validate(item) for item in response.json()]

    async def tree(self, hub: str, path: str = "", rev: str = "main") -> TreeResponse:
        """Return a hub's directory listing at the given path and revision."""
        response = await self._get(f"/hubs/{hub}/tree", {"path": path, "rev": rev})
        return TreeResponse.model_validate(response.json())

    async def raw(self, hub: str, path: str, rev: str = "main") -> RawFile:
        """Return the raw bytes and media metadata of a file at the given revision."""
        response = await self._get(f"/hubs/{hub}/raw", {"path": path, "rev": rev})
        if len(response.content) > self.max_bytes:
            raise FileTooLargeError(f"File exceeds {self.max_bytes} bytes.")
        info = media_info(path)
        return RawFile(
            content=response.content,
            content_type=info.content_type,
            path=path,
            size=len(response.content),
        )

    async def original_commit(self, hub: str, path: str, rev: str) -> str:
        """Resolve the commit that owns this regular upstream file."""
        response = await self._get(f"/hubs/{hub}/original", {"path": path, "rev": rev})
        return str(response.json()["commit"])

    async def refresh_hub(self, hub: str) -> None:
        """Populate the hub's cached Git repository before a workspace mount."""
        try:
            response = await self._client.post(f"/hubs/{hub}/refresh")
        except httpx.HTTPError as ex:
            raise FilesUnavailableError("Files service unreachable.") from ex
        _raise_status(response)

    async def log(self, hub: str, path: str, *, limit: int = MAX_LOG_COMMITS) -> list[LogEntry]:
        """Return commit history for the given path, newest first."""
        response = await self._get(f"/hubs/{hub}/log", {"path": path, "limit": limit})
        return [LogEntry.model_validate(item) for item in response.json()]

    async def diff(self, hub: str, path: str, from_rev: str, to_rev: str) -> str:
        """Return the unified diff of a text file between two revisions."""
        response = await self._get(
            f"/hubs/{hub}/diff", {"path": path, "from": from_rev, "to": to_rev}
        )
        return str(response.json()["diff"])

    async def wiki_summary(self) -> list[WikiSummaryEntry]:
        """Return batched metadata for every page in the `wiki` hub."""
        response = await self._get("/hubs/wiki/wiki-summary")
        return [WikiSummaryEntry.model_validate(item) for item in response.json()]
