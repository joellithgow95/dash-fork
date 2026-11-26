"""Coordinated artifact reads and writes across Postgres metadata, git hub and files service."""

import uuid
from collections.abc import Sequence
from pathlib import PurePosixPath

from dash.agent.workspace import Profile
from dash.artifacts import (
    DEFAULT_HUB,
    TEXT_KINDS,
    ArtifactKind,
    derive_filename,
    kind_from_filename,
    new_artifact_id,
)
from dash.artifacts.db import ArtifactStore
from dash.artifacts.git import ArtifactGitError, ArtifactWriter
from dash.artifacts.models import ArtifactDetail, ArtifactEdit, PatchError, apply_edits
from dash.db import Artifact
from dash.files import FileNotFoundError_, LogEntry, RawFile
from dash.files.client import FilesBackend


def version_entry(history: Sequence[LogEntry], version: int | None) -> LogEntry | None:
    """Return the requested version's log entry (or newest live entry when `version` is None)."""
    if not history:
        return None
    if version is None:
        return history[0]
    return next((entry for entry in history if entry.version == version), None)


class ArtifactService:
    """Executes git-backed artifact creates, updates, rollbacks and deletes in the worker."""

    def __init__(
        self,
        store: ArtifactStore,
        writer: ArtifactWriter,
        files: FilesBackend | None = None,
    ) -> None:
        self.store = store
        self.writer = writer
        self.files = files

    async def read_detail(
        self, artifact: Artifact, version: int | None = None
    ) -> ArtifactDetail | None:
        """Return an ArtifactDetail combining Postgres metadata with git log and raw bytes."""
        if self.files is None:
            return None
        try:
            history = await self.files.log(artifact.hub, artifact.path)
        except FileNotFoundError_:
            return None
        selected = version_entry(history, version)
        if selected is None or selected.status == "deleted":
            return None
        raw = await self.files.raw(artifact.hub, artifact.path, rev=selected.rev)
        return ArtifactDetail.from_parts(artifact, selected, raw, history)

    async def create_inline(
        self,
        *,
        title: str,
        content: str,
        kind: ArtifactKind = ArtifactKind.MARKDOWN,
        language: str | None = None,
        summary: str = "",
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[Artifact, str, int]:
        """Push an inline text artifact to `artifacts.git` first, then insert its Postgres row."""
        artifact_id = new_artifact_id(title)
        filename = derive_filename(title, kind, language)
        dest_path = f"{artifact_id}/{filename}"
        derived_kind, derived_lang = kind_from_filename(filename)
        effective_kind = kind if kind in TEXT_KINDS else derived_kind
        effective_lang = language.strip() if language else derived_lang
        written = await self.writer.write_inline(
            dest_path=dest_path,
            data=content.encode("utf-8"),
            summary=summary or f"Create {title}",
            conversation_id=conversation_id,
        )
        row = await self.store.insert(
            artifact_id=artifact_id,
            title=title,
            kind=effective_kind,
            language=effective_lang,
            hub=DEFAULT_HUB,
            path=dest_path,
            current_version=written.version,
            conversation_id=conversation_id,
        )
        return row, written.rev, written.version

    async def create_from_workspace(
        self,
        *,
        title: str,
        session: str,
        profile: Profile,
        workspace_path: str,
        summary: str = "",
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[Artifact, str, int]:
        """Copy a workspace file into `artifacts.git` first, then insert its Postgres row."""
        artifact_id = new_artifact_id(title)
        filename = PurePosixPath(workspace_path.strip()).name
        if not filename or filename in (".", ".."):
            raise ArtifactGitError("Workspace path must name a file.")
        dest_path = f"{artifact_id}/{filename}"
        kind, language = kind_from_filename(filename)
        written = await self.writer.write_from_workspace(
            session=session,
            profile=profile,
            workspace_path=workspace_path,
            dest_path=dest_path,
            summary=summary or f"Create {title}",
            conversation_id=conversation_id,
        )
        row = await self.store.insert(
            artifact_id=artifact_id,
            title=title,
            kind=kind,
            language=language,
            hub=DEFAULT_HUB,
            path=dest_path,
            current_version=written.version,
            conversation_id=conversation_id,
        )
        return row, written.rev, written.version

    async def update_inline(
        self,
        artifact_id: str,
        *,
        content: str,
        summary: str = "",
        title: str | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[Artifact, str, int] | None:
        """Append a new inline version (or no-op if bytes match HEAD) and update Postgres."""
        existing = await self.store.get(artifact_id)
        if existing is None:
            return None
        written = await self.writer.write_inline(
            dest_path=existing.path,
            data=content.encode("utf-8"),
            summary=summary or f"Update {title or existing.title}",
            conversation_id=conversation_id,
        )
        updated = await self.store.touch(artifact_id, current_version=written.version, title=title)
        return (updated or existing), written.rev, written.version

    async def update_from_workspace(
        self,
        artifact_id: str,
        *,
        session: str,
        profile: Profile,
        workspace_path: str,
        summary: str = "",
        title: str | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[Artifact, str, int] | None:
        """Copy a workspace file over an existing artifact's path in git and update Postgres."""
        existing = await self.store.get(artifact_id)
        if existing is None:
            return None
        written = await self.writer.write_from_workspace(
            session=session,
            profile=profile,
            workspace_path=workspace_path,
            dest_path=existing.path,
            summary=summary or f"Update {title or existing.title}",
            conversation_id=conversation_id,
        )
        updated = await self.store.touch(artifact_id, current_version=written.version, title=title)
        return (updated or existing), written.rev, written.version

    async def update_edits(
        self,
        artifact_id: str,
        *,
        edits: Sequence[ArtifactEdit],
        summary: str = "",
        title: str | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> tuple[Artifact, str, int] | None:
        """Apply ordered find-and-replace edits to a text artifact and commit to git."""
        existing = await self.store.get(artifact_id)
        if existing is None:
            return None
        if ArtifactKind(existing.kind) not in TEXT_KINDS:
            raise PatchError("Edits are only supported on text artifacts.")
        if self.files is not None:
            raw: RawFile = await self.files.raw(existing.hub, existing.path)
            current_bytes = raw.content
        else:
            current_bytes = await self.writer.read_head(existing.path)
        current_text = current_bytes.decode("utf-8")
        new_text = apply_edits(current_text, edits)
        return await self.update_inline(
            artifact_id,
            content=new_text,
            summary=summary,
            title=title,
            conversation_id=conversation_id,
        )

    async def rollback(
        self, artifact_id: str, target_version: int
    ) -> tuple[Artifact, str, int] | None:
        """Restore `target_version` as a new append-only commit in `artifacts.git`."""
        existing = await self.store.get(artifact_id)
        if existing is None or self.files is None:
            return None
        try:
            history = await self.files.log(existing.hub, existing.path)
        except FileNotFoundError_:
            return None
        selected = version_entry(history, target_version)
        if selected is None or selected.status == "deleted":
            return None
        written = await self.writer.rollback(
            dest_path=existing.path,
            target_rev=selected.rev,
            target_version=target_version,
            conversation_id=existing.conversation_id,
        )
        updated = await self.store.touch(artifact_id, current_version=written.version)
        return (updated or existing), written.rev, written.version

    async def delete(self, artifact_id: str) -> bool:
        """Delete the Postgres row first, then commit removal in `artifacts.git`."""
        removed = await self.store.delete(artifact_id)
        if removed is None:
            return False
        await self.writer.remove(
            dest_path=removed.path,
            artifact_id=removed.id,
            conversation_id=removed.conversation_id,
        )
        return True
