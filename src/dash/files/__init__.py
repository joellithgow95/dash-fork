"""Shared types, validation and content-type rules for the read-only files service and API."""

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel

DEFAULT_FILES_ROOT = "/config/hubs"
DEFAULT_FILES_MAX_BYTES = 10_000_000
MAX_TREE_ENTRIES = 5_000
MAX_LOG_COMMITS = 500
WIKI_HUB = "wiki"
ARTIFACTS_HUB = "artifacts"
BUILTIN_HUBS: tuple[str, ...] = (ARTIFACTS_HUB, WIKI_HUB)
BUILTIN_SUMMARIES: dict[str, str] = {
    ARTIFACTS_HUB: "Durable versioned outputs created in chat or workflows.",
    WIKI_HUB: "Memory wiki pages maintained by dash.",
}

REV_PATTERN = re.compile(r"^(?:main(?:~[0-9]+)?|[0-9a-f]{7,40})$")
SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")

RAW_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
}

PREVIEW_CSP = (
    "sandbox allow-scripts allow-forms allow-downloads; "
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "connect-src 'none'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'self'"
)

PREVIEW_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": PREVIEW_CSP,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
}


class FilesError(RuntimeError):
    """Base error raised by the files service or client."""


class FilesUnavailableError(FilesError):
    """Raised when the files service is not configured or unreachable."""


class FileNotFoundError_(FilesError):
    """Raised when a hub, path or revision does not exist."""


class FileBadRequestError(FilesError):
    """Raised when a path or revision fails validation."""


class FileTooLargeError(FilesError):
    """Raised when a file exceeds `FILES_MAX_BYTES`."""


class FileUnsupportedTypeError(FilesError):
    """Raised when preview or diff is requested for an unsupported media type."""


@dataclass(frozen=True)
class MediaInfo:
    """Content-type classification derived from a file's extension."""

    content_type: str
    kind: str
    language: str | None = None
    is_text: bool = False
    previewable: bool = False
    attachment_on_raw: bool = False


CODE_EXTENSIONS: dict[str, str | None] = {
    ".bash": "bash",
    ".c": "c",
    ".cfg": "ini",
    ".cjs": "javascript",
    ".conf": "ini",
    ".cpp": "cpp",
    ".css": "css",
    ".dockerfile": "dockerfile",
    ".env": None,
    ".gitignore": None,
    ".go": "go",
    ".h": "c",
    ".hpp": "cpp",
    ".ini": "ini",
    ".java": "java",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".php": "php",
    ".py": "python",
    ".rb": "ruby",
    ".rs": "rust",
    ".scss": "css",
    ".sh": "sh",
    ".sql": "sql",
    ".toml": "toml",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".txt": None,
    ".xml": "xml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".zsh": "sh",
}

TEXT_BASENAMES: dict[str, str | None] = {
    "dockerfile": "dockerfile",
    "license": None,
    "makefile": "makefile",
}


def media_info(path: str) -> MediaInfo:
    """Return the content-type allowlist entry for the given file path."""
    name = PurePosixPath(path).name.lower()
    suffix = PurePosixPath(name).suffix
    if suffix in (".md", ".markdown"):
        return MediaInfo("text/markdown; charset=utf-8", "markdown", is_text=True)
    if suffix in (".html", ".htm"):
        return MediaInfo(
            "text/html; charset=utf-8",
            "html",
            is_text=True,
            previewable=True,
            attachment_on_raw=True,
        )
    if suffix == ".svg":
        return MediaInfo(
            "image/svg+xml; charset=utf-8",
            "svg",
            is_text=True,
            previewable=True,
            attachment_on_raw=True,
        )
    if suffix == ".csv":
        return MediaInfo("text/csv; charset=utf-8", "csv", is_text=True)
    if suffix == ".json":
        return MediaInfo("application/json; charset=utf-8", "json", is_text=True)
    if suffix in CODE_EXTENSIONS:
        return MediaInfo(
            "text/plain; charset=utf-8", "code", language=CODE_EXTENSIONS[suffix], is_text=True
        )
    if name in TEXT_BASENAMES:
        return MediaInfo(
            "text/plain; charset=utf-8", "code", language=TEXT_BASENAMES[name], is_text=True
        )
    if suffix == ".png":
        return MediaInfo("image/png", "image")
    if suffix in (".jpg", ".jpeg"):
        return MediaInfo("image/jpeg", "image")
    if suffix == ".gif":
        return MediaInfo("image/gif", "image")
    if suffix == ".webp":
        return MediaInfo("image/webp", "image")
    if suffix == ".pdf":
        return MediaInfo("application/pdf", "pdf")
    return MediaInfo("application/octet-stream", "file", attachment_on_raw=True)


def validate_hub(hub: str, allowed: Collection[str]) -> str:
    """Return `hub` if it is in the allowed hub names, or raise FileNotFoundError_."""
    if hub not in allowed:
        raise FileNotFoundError_(f"Unknown hub: {hub}.")
    return hub


def validate_rev(rev: str) -> str:
    """Return `rev` if it is `main`, `main~N` or a 7-40 lowercase hex SHA, else raise 400."""
    cleaned = rev.strip()
    if not REV_PATTERN.fullmatch(cleaned):
        raise FileBadRequestError(f"Invalid revision: {rev!r}.")
    return cleaned


def validate_path(path: str, *, allow_empty: bool = False) -> str:
    """Return a clean relative POSIX path without `..`, leading `/` or NUL, else raise 400."""
    if "\x00" in path or "\\" in path:
        raise FileBadRequestError("Path contains unsupported characters.")
    if path.startswith("/"):
        raise FileBadRequestError("Path must be relative.")
    parts = [part for part in path.split("/") if part != ""]
    if any(part in (".", "..") for part in parts):
        raise FileBadRequestError("Path cannot contain '.' or '..'.")
    normalized = "/".join(parts)
    if not normalized and not allow_empty:
        raise FileBadRequestError("Path cannot be empty.")
    return normalized


def safe_download_filename(path: str) -> str:
    """Return a safe filename for Content-Disposition headers."""
    name = PurePosixPath(path).name
    cleaned = SAFE_FILENAME.sub("-", name).strip("-")
    return cleaned or "download"


class HubInfo(BaseModel):
    """One readable hub exposed by the files service."""

    builtin: bool
    name: str
    remote: bool = False
    summary: str = ""


class TreeEntry(BaseModel):
    """One file, directory or symlink in a hub's git tree."""

    content_type: str | None = None
    lfs: bool = False
    path: str
    size: int = 0
    type: Literal["file", "dir", "symlink"]


class TreeResponse(BaseModel):
    """Directory listing of a hub at a revision."""

    entries: list[TreeEntry]
    hub: str
    path: str
    rev: str
    truncated: bool = False


class LogEntry(BaseModel):
    """One commit touching a path, numbered from 1 at the oldest."""

    conversation_id: str | None = None
    message_id: int | None = None
    rev: str
    status: Literal["added", "modified", "deleted"] = "modified"
    summary: str
    time: datetime
    version: int


class WikiSummaryEntry(BaseModel):
    """Summary metadata for one wiki page read from the `wiki` hub."""

    chars: int
    name: str
    title: str
    updated_at: datetime


@dataclass(frozen=True)
class RawFile:
    """Raw file bytes and media metadata read from a hub."""

    content: bytes
    content_type: str
    path: str
    size: int
