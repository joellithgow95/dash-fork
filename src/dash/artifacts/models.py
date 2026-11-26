"""Pydantic models and prompt rendering for git-backed artifacts."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from dash.artifacts import (
    MAX_CONTENT_CHARS,
    MAX_LANGUAGE_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TITLE_CHARS,
    TEXT_KINDS,
    ArtifactKind,
)
from dash.db import Artifact
from dash.files import LogEntry, RawFile


class ArtifactSummary(BaseModel):
    """Metadata for one artifact, without its body."""

    conversation_id: str | None
    created_at: datetime
    current_version: int
    hub: str
    id: str
    kind: ArtifactKind
    language: str | None
    path: str
    title: str
    updated_at: datetime

    @classmethod
    def from_row(cls, row: Artifact) -> "ArtifactSummary":
        """Return an ArtifactSummary built from a database row."""
        return cls(
            conversation_id=str(row.conversation_id) if row.conversation_id else None,
            created_at=row.created_at,
            current_version=row.current_version,
            hub=row.hub,
            id=row.id,
            kind=ArtifactKind(row.kind),
            language=row.language,
            path=row.path,
            title=row.title,
            updated_at=row.updated_at,
        )


class ArtifactVersionMeta(BaseModel):
    """Metadata for one git-backed version of an artifact."""

    conversation_id: str | None = None
    created_at: datetime
    message_id: int | None = None
    rev: str
    status: Literal["added", "modified", "deleted"] = "modified"
    summary: str
    version: int

    @classmethod
    def from_log(cls, entry: LogEntry) -> "ArtifactVersionMeta":
        """Return an ArtifactVersionMeta built from a git log entry."""
        return cls(
            conversation_id=entry.conversation_id,
            created_at=entry.time,
            message_id=entry.message_id,
            rev=entry.rev,
            status=entry.status,
            summary=entry.summary,
            version=entry.version,
        )


class ArtifactVersionOut(ArtifactVersionMeta):
    """One version of an artifact, including decoded text content when applicable."""

    content: str
    content_type: str
    is_binary: bool = False
    size: int

    @classmethod
    def from_raw(cls, entry: LogEntry, raw: RawFile, kind: ArtifactKind) -> "ArtifactVersionOut":
        """Return an ArtifactVersionOut built from a log entry and raw file."""
        is_binary = kind not in TEXT_KINDS
        text = "" if is_binary else raw.content.decode("utf-8", errors="replace")
        return cls(
            content=text,
            content_type=raw.content_type,
            conversation_id=entry.conversation_id,
            created_at=entry.time,
            is_binary=is_binary,
            message_id=entry.message_id,
            rev=entry.rev,
            size=raw.size,
            status=entry.status,
            summary=entry.summary,
            version=entry.version,
        )


class ArtifactDetail(ArtifactSummary):
    """An artifact with the requested version's content and its version history."""

    content: str
    content_type: str
    is_binary: bool = False
    rev: str
    size: int
    summary: str
    version: int
    versions: list[ArtifactVersionMeta]

    @classmethod
    def from_parts(
        cls,
        artifact: Artifact,
        selected: LogEntry,
        raw: RawFile,
        history: Sequence[LogEntry],
    ) -> "ArtifactDetail":
        """Return an ArtifactDetail combining Postgres metadata, raw file and git history."""
        kind = ArtifactKind(artifact.kind)
        is_binary = kind not in TEXT_KINDS
        text = "" if is_binary else raw.content.decode("utf-8", errors="replace")
        return cls(
            content=text,
            content_type=raw.content_type,
            conversation_id=str(artifact.conversation_id) if artifact.conversation_id else None,
            created_at=artifact.created_at,
            current_version=artifact.current_version,
            hub=artifact.hub,
            id=artifact.id,
            is_binary=is_binary,
            kind=kind,
            language=artifact.language,
            path=artifact.path,
            rev=selected.rev,
            size=raw.size,
            summary=selected.summary,
            title=artifact.title,
            updated_at=artifact.updated_at,
            version=selected.version,
            versions=[ArtifactVersionMeta.from_log(entry) for entry in history],
        )


class NewArtifact(BaseModel):
    """Request body to create a new text artifact via the API."""

    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)
    conversation_id: str | None = None
    kind: ArtifactKind = ArtifactKind.MARKDOWN
    language: str | None = Field(default=None, max_length=MAX_LANGUAGE_CHARS)
    summary: str = Field(default="", max_length=MAX_SUMMARY_CHARS)
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)


class NewVersion(BaseModel):
    """Request body to append a new version to an existing artifact."""

    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)
    summary: str = Field(default="", max_length=MAX_SUMMARY_CHARS)
    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE_CHARS)


class ArtifactUpdate(BaseModel):
    """Request body to rename an artifact."""

    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)


class RollbackRequest(BaseModel):
    """Request body to restore a prior version as a new commit."""

    version: int = Field(ge=1)


class ArtifactEdit(BaseModel):
    """One exact find-and-replace edit applied to an artifact's current content."""

    new: str
    old: str = Field(min_length=1)


class PatchError(ValueError):
    """Raised when an artifact edit cannot be applied unambiguously."""


def apply_edits(content: str, edits: Sequence[ArtifactEdit]) -> str:
    """Return `content` after applying each exact edit in order, or raise PatchError."""
    if not edits:
        raise PatchError("Provide at least one edit.")
    updated = content
    for index, edit in enumerate(edits, start=1):
        matches = updated.count(edit.old)
        if matches == 0:
            raise PatchError(f"Edit {index}: target text not found.")
        if matches > 1:
            raise PatchError(
                f"Edit {index}: target text matched {matches} times; include more context."
            )
        updated = updated.replace(edit.old, edit.new, 1)
    if not updated:
        raise PatchError("Resulting artifact content cannot be empty.")
    if len(updated) > MAX_CONTENT_CHARS:
        raise PatchError(f"Resulting artifact exceeds {MAX_CONTENT_CHARS} characters.")
    return updated


def render_artifacts(rows: Sequence[Artifact]) -> str | None:
    """Return a bulleted summary of the conversation's artifacts for turn instructions."""
    if not rows:
        return None
    lines = [
        f"- {row.id} ({row.kind}, v{row.current_version}, {row.path}): {row.title}" for row in rows
    ]
    return "Artifacts in this thread:\n" + "\n".join(lines)
