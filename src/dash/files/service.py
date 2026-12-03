"""Read-only HTTP service reading bare hub repositories under `/config/hubs` via git objects."""

import asyncio
import re
from collections.abc import Mapping
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Response

from dash.catalog import Catalog
from dash.files import (
    ARTIFACTS_HUB,
    BUILTIN_HUBS,
    BUILTIN_SUMMARIES,
    DEFAULT_FILES_MAX_BYTES,
    MAX_LOG_COMMITS,
    MAX_TREE_ENTRIES,
    WIKI_HUB,
    FileBadRequestError,
    FileNotFoundError_,
    FilesUnavailableError,
    FileTooLargeError,
    FileUnsupportedTypeError,
    HubInfo,
    LogEntry,
    RawFile,
    TreeEntry,
    TreeResponse,
    WikiSummaryEntry,
    media_info,
    validate_hub,
    validate_path,
    validate_rev,
)
from dash.files.mirrors import HubMirrors

WIKI_PAGE_NAME = re.compile(r"[A-Za-z0-9_-]+")
WIKI_HEADING = re.compile(r"^# (.+)$", re.MULTILINE)
GIT_TIMEOUT_SECONDS = 30.0
CONVERSATION_TRAILER = "Dash-Conversation:"
MESSAGE_TRAILER = "Dash-Message:"
LFS_POINTER = re.compile(
    rb"version https://git-lfs\.github\.com/spec/v1\n(?:ext-[^\n]+\n)*"
    rb"oid sha256:[a-f0-9]{64}\nsize ([0-9]{1,19})\n?"
)


def _lfs_size(content: bytes) -> int | None:
    """Read the payload size from a Git LFS pointer."""
    match = LFS_POINTER.fullmatch(content)
    return int(match[1]) if match else None


def allowed_hubs(catalog: Catalog) -> dict[str, HubInfo]:
    """Return the built-in and catalog hubs in display order (built-ins first)."""
    builtins = {
        name: HubInfo(builtin=True, name=name, summary=BUILTIN_SUMMARIES[name])
        for name in BUILTIN_HUBS
    }
    extras = {
        hub.name: HubInfo(
            builtin=False, name=hub.name, summary=hub.summary, remote=hub.upstream is not None
        )
        for hub in sorted(catalog.hubs, key=lambda h: h.name)
    }
    return {**builtins, **extras}


def _page_title(name: str, text: str) -> str:
    """Return the first top-level `# ` heading of a markdown page, or its name."""
    match = WIKI_HEADING.search(text)
    return match.group(1).strip() if match else name


def _parse_trailers(body: str) -> tuple[str, str | None, int | None]:
    """Return `(summary, conversation_id, message_id)` extracted from a commit message."""
    lines = body.strip().splitlines()
    summary = lines[0].strip() if lines else ""
    conversation_id: str | None = None
    message_id: int | None = None
    for line in lines[1:]:
        stripped = line.strip()
        if stripped.startswith(CONVERSATION_TRAILER):
            value = stripped.removeprefix(CONVERSATION_TRAILER).strip()
            conversation_id = value or None
        elif stripped.startswith(MESSAGE_TRAILER):
            value = stripped.removeprefix(MESSAGE_TRAILER).strip()
            if value.isdigit():
                message_id = int(value)
    return summary, conversation_id, message_id


def _map_status(code: str) -> Literal["added", "modified", "deleted"]:
    """Map a git `--name-status` status letter to a log entry status."""
    if code.startswith("A"):
        return "added"
    if code.startswith("D"):
        return "deleted"
    return "modified"


class GitReader:
    """Reads git objects from bare hub repositories without touching any working tree."""

    def __init__(
        self,
        root: Path,
        hubs: Mapping[str, HubInfo],
        *,
        max_bytes: int = DEFAULT_FILES_MAX_BYTES,
        mirrors: HubMirrors | None = None,
    ) -> None:
        self.root = root
        self.hubs = dict(hubs)
        self.max_bytes = max_bytes
        self.mirrors = mirrors

    async def _bare_path(self, hub: str) -> Path:
        validate_hub(hub, self.hubs)
        if self.mirrors is not None and hub in self.mirrors.upstreams:
            return await self.mirrors.refresh(hub)
        bare = self.root / f"{hub}.git"
        if not bare.is_dir():
            raise FileNotFoundError_(f"Hub {hub!r} has no repository yet.")
        return bare

    async def _git(
        self,
        bare: Path,
        *args: str,
        stdin: bytes | None = None,
        check: bool = True,
    ) -> tuple[int, bytes, bytes]:
        """Run git against a bare repo with `safe.directory=*` and no shell."""
        process = await asyncio.create_subprocess_exec(
            "git",
            "-c",
            "safe.directory=*",
            "--git-dir",
            str(bare),
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(stdin), timeout=GIT_TIMEOUT_SECONDS
            )
        except TimeoutError as ex:
            process.kill()
            await process.wait()
            raise RuntimeError("git timed out") from ex
        code = process.returncode if process.returncode is not None else 1
        if check and code != 0:
            raise FileNotFoundError_(stderr.decode(errors="replace").strip() or "git object error")
        return code, stdout, stderr

    async def list_hubs(self) -> list[HubInfo]:
        """Return every allowed hub, built-ins first."""
        return list(self.hubs.values())

    async def _set_lfs_sizes(self, bare: Path, blobs: dict[str, list[TreeEntry]]) -> None:
        """Set sizes on pointer entries using one bounded Git read."""
        if not blobs:
            return
        _, output, _ = await self._git(
            bare, "cat-file", "--batch", stdin="".join(f"{sha}\n" for sha in blobs).encode()
        )
        stream = BytesIO(output)
        for entries in blobs.values():
            header = stream.readline().split()
            if len(header) != 3:
                continue
            size = _lfs_size(stream.read(int(header[2])))
            stream.read(1)
            if size is not None:
                for entry in entries:
                    entry.lfs = True
                    entry.size = size

    async def tree(self, hub: str, path: str = "", rev: str = "main") -> TreeResponse:
        """List files, directories and symlinks in a hub at the given path and revision."""
        clean_path = validate_path(path, allow_empty=True)
        clean_rev = validate_rev(rev)
        bare = await self._bare_path(hub)
        spec = f"{clean_rev}:{clean_path}" if clean_path else clean_rev
        code, obj_type, _ = await self._git(bare, "cat-file", "-t", spec, check=False)
        if code != 0 or obj_type.strip() not in (b"tree", b"commit"):
            raise FileNotFoundError_(f"No directory at {clean_path or '/'} on {clean_rev}.")
        _, out, _ = await self._git(bare, "ls-tree", "-l", "-z", spec)
        entries: list[TreeEntry] = []
        candidates: dict[str, list[TreeEntry]] = {}
        truncated = False
        prefix = f"{clean_path}/" if clean_path else ""
        for record in (r for r in out.split(b"\x00") if r):
            if len(entries) >= MAX_TREE_ENTRIES:
                truncated = True
                break
            meta_bytes, _, name_bytes = record.partition(b"\t")
            parts = meta_bytes.decode("utf-8", errors="replace").split()
            if len(parts) < 4:
                continue
            mode, kind, sha, size_str = parts[0], parts[1], parts[2], parts[3]
            name = name_bytes.decode("utf-8", errors="replace")
            full_path = f"{prefix}{name}"
            if mode == "040000":
                entries.append(TreeEntry(path=full_path, type="dir", size=0, content_type=None))
            elif mode == "120000":
                entries.append(TreeEntry(path=full_path, type="symlink", size=0, content_type=None))
            else:
                size = int(size_str) if size_str.isdigit() else 0
                info = media_info(full_path)
                entry = TreeEntry(
                    path=full_path, type="file", size=size, content_type=info.content_type
                )
                entries.append(entry)
                if self.hubs[hub].remote and kind == "blob" and 120 <= size <= 1024:
                    candidates.setdefault(sha, []).append(entry)
        await self._set_lfs_sizes(bare, candidates)
        return TreeResponse(
            entries=entries, hub=hub, path=clean_path, rev=clean_rev, truncated=truncated
        )

    async def _file_blob(self, bare: Path, clean_path: str, clean_rev: str) -> str:
        """Resolve a regular file to its blob ID."""
        code, listing, _ = await self._git(
            bare, "ls-tree", "-z", clean_rev, "--", clean_path, check=False
        )
        records = [r for r in listing.split(b"\x00") if r] if code == 0 else []
        if not records:
            raise FileNotFoundError_(f"No file at {clean_path} on {clean_rev}.")
        meta_bytes, _, name_bytes = records[0].partition(b"\t")
        if name_bytes.decode("utf-8", errors="replace") != clean_path:
            raise FileNotFoundError_(f"No file at {clean_path} on {clean_rev}.")
        parts = meta_bytes.decode("utf-8", errors="replace").split()
        if len(parts) < 3 or parts[0] == "120000" or parts[1] != "blob":
            raise FileNotFoundError_(f"Path {clean_path} is not a regular file.")
        return parts[2]

    async def raw(self, hub: str, path: str, rev: str = "main") -> RawFile:
        """Read a regular file's raw bytes from a hub at the given revision."""
        clean_path = validate_path(path)
        clean_rev = validate_rev(rev)
        bare = await self._bare_path(hub)
        sha = await self._file_blob(bare, clean_path, clean_rev)
        _, size_bytes, _ = await self._git(bare, "cat-file", "-s", sha)
        size = int(size_bytes.strip())
        if size > self.max_bytes:
            raise FileTooLargeError(f"File exceeds {self.max_bytes} bytes ({size} bytes).")
        _, content, _ = await self._git(bare, "cat-file", "blob", sha)
        if self.hubs[hub].remote and _lfs_size(content) is not None:
            raise FileUnsupportedTypeError("Use Open original to download this Git LFS file.")
        info = media_info(clean_path)
        return RawFile(content=content, content_type=info.content_type, path=clean_path, size=size)

    async def original_commit(self, hub: str, path: str, rev: str) -> str:
        """Resolve the commit that owns this regular upstream file."""
        clean_path = validate_path(path)
        clean_rev = validate_rev(rev)
        validate_hub(hub, self.hubs)
        if self.mirrors is None or hub not in self.mirrors.upstreams:
            raise FileNotFoundError_(f"Hub {hub!r} has no Gitea upstream.")
        bare = await self._bare_path(hub)
        _, commit, _ = await self._git(bare, "rev-parse", "--verify", f"{clean_rev}^{{commit}}")
        sha = commit.decode("ascii").strip()
        await self._file_blob(bare, clean_path, sha)
        return sha

    async def refresh_hub(self, hub: str) -> None:
        """Prepare the read-only cache before a workspace mount."""
        await self._bare_path(hub)

    async def log(self, hub: str, path: str, *, limit: int = MAX_LOG_COMMITS) -> list[LogEntry]:
        """Return commits touching `path` on `main`, newest first, anchored to total count."""
        clean_path = validate_path(path)
        bare = await self._bare_path(hub)
        capped = max(1, min(limit, MAX_LOG_COMMITS))
        code, count_out, _ = await self._git(
            bare, "rev-list", "--count", "main", "--", clean_path, check=False
        )
        total = int(count_out.strip()) if code == 0 and count_out.strip().isdigit() else 0
        if total == 0:
            raise FileNotFoundError_(f"No history for {clean_path} in {hub}.")
        _, out, _ = await self._git(
            bare,
            "log",
            f"-n{capped}",
            "--name-status",
            "--format=%x1e%H%x1f%aI%x1f%B%x1f",
            "main",
            "--",
            clean_path,
        )
        entries: list[LogEntry] = []
        raw_records = [
            chunk for chunk in out.decode("utf-8", errors="replace").split("\x1e") if chunk
        ]
        for idx, chunk in enumerate(raw_records):
            fields = chunk.split("\x1f")
            if len(fields) < 4:
                continue
            rev, iso_time, body, status_block = fields[0], fields[1], fields[2], fields[3]
            summary, conversation_id, message_id = _parse_trailers(body)
            status_line = next(
                (line.strip() for line in status_block.splitlines() if line.strip()), ""
            )
            status = _map_status(status_line.split("\t", 1)[0] if status_line else "M")
            entries.append(
                LogEntry(
                    conversation_id=conversation_id,
                    message_id=message_id,
                    rev=rev.strip(),
                    status=status,
                    summary=summary,
                    time=datetime.fromisoformat(iso_time.strip()),
                    version=total - idx,
                )
            )
        return entries

    async def diff(self, hub: str, path: str, from_rev: str, to_rev: str) -> str:
        """Return a unified diff of a text file between two revisions."""
        clean_path = validate_path(path)
        info = media_info(clean_path)
        if not info.is_text:
            raise FileUnsupportedTypeError(f"Diff is only supported for text files: {clean_path}.")
        clean_from = validate_rev(from_rev)
        clean_to = validate_rev(to_rev)
        bare = await self._bare_path(hub)
        for rev in (clean_from, clean_to):
            code, _, _ = await self._git(
                bare, "rev-parse", "--verify", f"{rev}^{{commit}}", check=False
            )
            if code != 0:
                raise FileNotFoundError_(f"Unknown revision: {rev}.")
        _, out, _ = await self._git(bare, "diff", clean_from, clean_to, "--", clean_path)
        return out.decode("utf-8", errors="replace")

    async def wiki_summary(self) -> list[WikiSummaryEntry]:
        """Return `{name, title, updated_at, chars}` for every wiki page in batched git calls."""
        bare = self.root / f"{WIKI_HUB}.git"
        if not bare.is_dir():
            return []
        code, listing, _ = await self._git(bare, "ls-tree", "-z", "main", check=False)
        if code != 0:
            return []
        blobs: list[tuple[str, str, str]] = []
        for record in (r for r in listing.split(b"\x00") if r):
            meta_bytes, _, name_bytes = record.partition(b"\t")
            parts = meta_bytes.decode("utf-8", errors="replace").split()
            filename = name_bytes.decode("utf-8", errors="replace")
            if len(parts) < 3 or parts[0] == "120000" or parts[1] != "blob":
                continue
            if not filename.endswith(".md") or filename == "WIKI.md":
                continue
            stem = filename.removesuffix(".md")
            if not WIKI_PAGE_NAME.fullmatch(stem):
                continue
            blobs.append((filename, stem, parts[2]))
        if not blobs:
            return []
        batch_input = "".join(f"{sha}\n" for _, _, sha in blobs).encode("utf-8")
        _, batch_out, _ = await self._git(bare, "cat-file", "--batch", stdin=batch_input)
        parsed_blobs: dict[str, str] = {}
        offset = 0
        for filename, _stem, _sha in blobs:
            nl = batch_out.find(b"\n", offset)
            if nl == -1:
                break
            header = batch_out[offset:nl].decode("utf-8", errors="replace").split()
            offset = nl + 1
            if len(header) < 3 or header[1] != "blob":
                continue
            size = int(header[2])
            body = batch_out[offset : offset + size].decode("utf-8", errors="replace")
            offset += size + 1
            parsed_blobs[filename] = body
        wanted = {filename for filename, _, _ in blobs}
        timestamps: dict[str, datetime] = {}
        _, log_out, _ = await self._git(
            bare, "log", "--format=%x1e%aI", "--name-only", "main", check=False
        )
        for chunk in (c for c in log_out.decode("utf-8", errors="replace").split("\x1e") if c):
            lines = [line.strip() for line in chunk.splitlines() if line.strip()]
            if not lines:
                continue
            commit_time = datetime.fromisoformat(lines[0])
            for touched in lines[1:]:
                if touched in wanted and touched not in timestamps:
                    timestamps[touched] = commit_time
            if len(timestamps) == len(wanted):
                break
        fallback_time = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
        return sorted(
            [
                WikiSummaryEntry(
                    chars=len(parsed_blobs.get(filename, "")),
                    name=stem,
                    title=_page_title(stem, parsed_blobs.get(filename, "")),
                    updated_at=timestamps.get(filename, fallback_time),
                )
                for filename, stem, _ in blobs
                if filename in parsed_blobs
            ],
            key=lambda item: item.name,
        )


def _http_error(ex: Exception) -> HTTPException:
    """Map a FilesError to the matching HTTP status code."""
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


def create_files_service_app(reader: GitReader) -> FastAPI:
    """Return the read-only FastAPI app run by `dash files`."""
    app = FastAPI(title="dash-files", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/hubs")
    async def list_hubs() -> list[HubInfo]:
        return await reader.list_hubs()

    @app.get("/hubs/{hub}/tree")
    async def get_tree(hub: str, path: str = "", rev: str = "main") -> TreeResponse:
        try:
            return await reader.tree(hub, path=path, rev=rev)
        except Exception as ex:
            raise _http_error(ex) from ex

    @app.get("/hubs/{hub}/raw")
    async def get_raw(hub: str, path: str, rev: str = "main") -> Response:
        try:
            raw = await reader.raw(hub, path=path, rev=rev)
        except Exception as ex:
            raise _http_error(ex) from ex
        return Response(content=raw.content, media_type=raw.content_type)

    @app.get("/hubs/{hub}/log")
    async def get_log(
        hub: str,
        path: str,
        limit: Annotated[int, Query(ge=1, le=MAX_LOG_COMMITS)] = MAX_LOG_COMMITS,
    ) -> list[LogEntry]:
        try:
            return await reader.log(hub, path=path, limit=limit)
        except Exception as ex:
            raise _http_error(ex) from ex

    @app.get("/hubs/{hub}/diff")
    async def get_diff(
        hub: str,
        path: str,
        from_rev: Annotated[str, Query(alias="from")],
        to_rev: Annotated[str, Query(alias="to")],
    ) -> dict[str, Any]:
        try:
            diff = await reader.diff(hub, path=path, from_rev=from_rev, to_rev=to_rev)
        except Exception as ex:
            raise _http_error(ex) from ex
        return {"diff": diff, "from": from_rev, "path": path, "to": to_rev}

    @app.get("/hubs/{hub}/original")
    async def get_original(hub: str, path: str, rev: str = "main") -> dict[str, str]:
        try:
            return {"commit": await reader.original_commit(hub, path, rev)}
        except Exception as ex:
            raise _http_error(ex) from ex

    @app.post("/hubs/{hub}/refresh", status_code=204)
    async def refresh_hub(hub: str) -> Response:
        try:
            await reader.refresh_hub(hub)
            return Response(status_code=204)
        except Exception as ex:
            raise _http_error(ex) from ex

    @app.get("/hubs/wiki/wiki-summary")
    async def get_wiki_summary() -> list[WikiSummaryEntry]:
        try:
            return await reader.wiki_summary()
        except Exception as ex:
            raise _http_error(ex) from ex

    return app


def create_files_production_app() -> FastAPI:
    """Build the `dash files` FastAPI app from environment variables."""
    import os

    from dash.agent.workspace import REMOTE_HUBS_ROOT
    from dash.files import DEFAULT_FILES_ROOT

    root = Path(os.environ.get("FILES_ROOT", DEFAULT_FILES_ROOT))
    max_bytes = int(os.environ.get("FILES_MAX_BYTES", str(DEFAULT_FILES_MAX_BYTES)))
    catalog = Catalog.parse(os.environ.get("WORKSPACE_CATALOG", ""))
    upstreams = {hub.name: hub.upstream for hub in catalog.hubs if hub.upstream is not None}
    mirrors = HubMirrors(
        Path(os.environ.get("REMOTE_HUBS_ROOT", REMOTE_HUBS_ROOT)),
        upstreams,
        username=os.environ.get("GITEA_READ_USERNAME", ""),
        token=os.environ.get("GITEA_READ_TOKEN", ""),
    )
    return create_files_service_app(
        GitReader(root, allowed_hubs(catalog), max_bytes=max_bytes, mirrors=mirrors)
    )


__all__ = [
    "ARTIFACTS_HUB",
    "WIKI_HUB",
    "GitReader",
    "allowed_hubs",
    "create_files_production_app",
    "create_files_service_app",
]
