"""Postgres metadata store for git-backed artifacts (never holds file bytes)."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dash.artifacts import DEFAULT_HUB, DEFAULT_LIMIT, ArtifactKind
from dash.db import Artifact


class ArtifactStore:
    """Stores artifact metadata rows pointing into a bare git hub."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._session = sessions

    async def list(
        self,
        *,
        conversation_id: uuid.UUID | None = None,
        kind: ArtifactKind | None = None,
        query: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> Sequence[Artifact]:
        """Return matching artifact metadata rows ordered by most recently updated."""
        stmt = select(Artifact).order_by(Artifact.updated_at.desc(), Artifact.id).limit(limit)
        if conversation_id is not None:
            stmt = stmt.where(Artifact.conversation_id == conversation_id)
        if kind is not None:
            stmt = stmt.where(Artifact.kind == kind.value)
        if query and query.strip():
            pattern = f"%{query.strip()}%"
            stmt = stmt.where(Artifact.title.ilike(pattern) | Artifact.id.ilike(pattern))
        async with self._session() as session:
            return (await session.scalars(stmt)).all()

    async def get(self, artifact_id: str) -> Artifact | None:
        """Return the artifact metadata row for the given id, or None."""
        async with self._session() as session:
            return await session.get(Artifact, artifact_id)

    async def insert(
        self,
        *,
        artifact_id: str,
        title: str,
        kind: ArtifactKind,
        path: str,
        hub: str = DEFAULT_HUB,
        language: str | None = None,
        current_version: int = 1,
        conversation_id: uuid.UUID | None = None,
    ) -> Artifact:
        """Insert a new artifact metadata row after its initial git commit has been pushed."""
        now = datetime.now(UTC)
        row = Artifact(
            conversation_id=conversation_id,
            created_at=now,
            current_version=current_version,
            hub=hub,
            id=artifact_id,
            kind=kind.value,
            language=language or None,
            path=path,
            title=title,
            updated_at=now,
        )
        async with self._session() as session, session.begin():
            session.add(row)
            await session.flush()
            await session.refresh(row)
        return row

    async def touch(
        self,
        artifact_id: str,
        *,
        current_version: int,
        title: str | None = None,
        kind: ArtifactKind | None = None,
        language: str | None = None,
    ) -> Artifact | None:
        """Update an artifact's version counter and optional metadata after a git push."""
        values: dict[str, object] = {
            "current_version": current_version,
            "updated_at": datetime.now(UTC),
        }
        if title is not None:
            values["title"] = title
        if kind is not None:
            values["kind"] = kind.value
        if language is not None:
            values["language"] = language
        stmt = (
            update(Artifact)
            .where(Artifact.id == artifact_id)
            .values(**values)
            .returning(Artifact)
            .execution_options(populate_existing=True)
        )
        async with self._session() as session, session.begin():
            return (await session.scalars(stmt)).one_or_none()

    async def update_title(self, artifact_id: str, title: str) -> Artifact | None:
        """Rename the artifact and return it, or None if it does not exist."""
        stmt = (
            update(Artifact)
            .where(Artifact.id == artifact_id)
            .values(title=title, updated_at=func.now())
            .returning(Artifact)
            .execution_options(populate_existing=True)
        )
        async with self._session() as session, session.begin():
            return (await session.scalars(stmt)).one_or_none()

    async def delete(self, artifact_id: str) -> Artifact | None:
        """Delete the artifact metadata row and return it so git removal can follow."""
        stmt = delete(Artifact).where(Artifact.id == artifact_id).returning(Artifact)
        async with self._session() as session, session.begin():
            return (await session.scalars(stmt)).one_or_none()
