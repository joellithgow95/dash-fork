import base64
import binascii
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, cast

from pydantic import BaseModel
from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dash.db import DataSource, TimelineEntry
from dash.queue import UPDATE
from dash.sources.common import Source

CURSOR_PREFIX = "source:"
MAX_SOURCE_ID = 2**63 - 1


class BadCursorError(ValueError):
    """A cursor that `encode_cursor` did not issue."""


class SourceFilter(BaseModel):
    """Which sources a listing keeps. A field left as None keeps everything."""

    contains: str | None = None
    enabled: bool | None = None
    kind: str | None = None

    def clauses(self) -> list[ColumnElement[bool]]:
        """Return the SQL conditions for the fields that are set."""
        return [
            clause
            for clause in (
                None if self.kind is None else DataSource.kind == self.kind,
                None if self.enabled is None else DataSource.enabled == self.enabled,
                None
                if self.contains is None
                else DataSource.target.icontains(self.contains, autoescape=True),
            )
            if clause is not None
        ]


def encode_cursor(source_id: int, prefix: str = CURSOR_PREFIX) -> str:
    """Return an opaque cursor that continues after the given id."""
    return base64.urlsafe_b64encode(f"{prefix}{source_id}".encode()).decode()


def decode_cursor(cursor: str, prefix: str = CURSOR_PREFIX) -> int:
    """Return the id in the given cursor, or raise BadCursorError if it is not one."""
    try:
        text = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
    except (binascii.Error, UnicodeError) as ex:
        raise BadCursorError(cursor) from ex
    digits = text.removeprefix(prefix)
    if digits == text or not digits.isascii() or not digits.isdigit():
        raise BadCursorError(cursor)
    source_id = int(digits)
    if source_id > MAX_SOURCE_ID or encode_cursor(source_id, prefix) != cursor:
        raise BadCursorError(cursor)
    return source_id


def is_due(row: DataSource, now: datetime) -> bool:
    """Return True if the given source is enabled and its interval has passed."""
    return row.enabled and (
        row.checked_at is None or row.checked_at + timedelta(minutes=row.every_minutes) <= now
    )


class SourceStore:
    """Data sources that the user configures in the Data panel."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._session = sessions

    async def sources(self) -> Sequence[DataSource]:
        """Return every stored source."""
        async with self._session() as session:
            return (await session.scalars(select(DataSource).order_by(DataSource.id))).all()

    async def page(self, where: SourceFilter, after_id: int, limit: int) -> Sequence[DataSource]:
        """Return up to `limit` matching sources with an id above `after_id`, by id."""
        async with self._session() as session:
            return (
                await session.scalars(
                    select(DataSource)
                    .where(DataSource.id > after_id, *where.clauses())
                    .order_by(DataSource.id)
                    .limit(limit)
                )
            ).all()

    async def count(self, where: SourceFilter) -> int:
        """Return how many sources match the given filter."""
        async with self._session() as session:
            return (
                await session.scalar(
                    select(func.count()).select_from(DataSource).where(*where.clauses())
                )
                or 0
            )

    async def last_item_at(self, specs: Sequence[str]) -> dict[str, datetime]:
        """Return when each given `kind:target` source last produced an item, if it ever did."""
        if not specs:
            return {}
        origin = TimelineEntry.data["source"].astext
        async with self._session() as session:
            rows = await session.execute(
                select(origin, func.max(TimelineEntry.created_at))
                .where(TimelineEntry.kind == UPDATE, origin.in_(specs))
                .group_by(origin)
            )
            return dict(rows.all())

    async def due(self, now: datetime) -> list[DataSource]:
        """Return the sources that are due for a check at the given time."""
        return [row for row in await self.sources() if is_due(row, now)]

    async def add(self, source: Source, every_minutes: int, route: str | None = None) -> DataSource:
        """Insert or update the given source and return its row."""
        changes: dict[str, Any] = {
            "every_minutes": every_minutes,
            "enabled": True,
            **({"route": route} if route else {}),
        }
        statement = (
            insert(DataSource)
            .values({"kind": source.kind, "target": source.target, "route": route, **changes})
            .on_conflict_do_update(index_elements=["kind", "target"], set_=changes)
            .returning(DataSource)
        )
        async with self._session() as session, session.begin():
            return (await session.scalars(statement)).one()

    async def update(self, source_id: int, **values: Any) -> DataSource | None:
        """Change the given fields of a source and return its row."""
        if not values:
            async with self._session() as session:
                return await session.get(DataSource, source_id)
        async with self._session() as session, session.begin():
            return (
                await session.scalars(
                    update(DataSource)
                    .where(DataSource.id == source_id)
                    .values(values)
                    .returning(DataSource)
                )
            ).one_or_none()

    async def mark_checked(self, source_ids: Sequence[int], now: datetime) -> None:
        """Record that the given sources were checked at the given time."""
        if not source_ids:
            return
        async with self._session() as session, session.begin():
            await session.execute(
                update(DataSource).where(DataSource.id.in_(source_ids)).values(checked_at=now)
            )

    async def delete(self, source_id: int) -> bool:
        """Delete the given source. Return True if it existed."""
        async with self._session() as session, session.begin():
            result = await session.execute(delete(DataSource).where(DataSource.id == source_id))
            return bool(cast("CursorResult[Any]", result).rowcount)
