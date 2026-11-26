from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from dash.db import DataSource
from dash.router import Action
from dash.sources.common import Source
from dash.sources.db import SourceStore
from dash.sources.inputs import KINDS
from dash.sources.inputs.web import Web

DEFAULT_MINUTES = 60
MIN_MINUTES = 5
MAX_MINUTES = 60 * 24 * 7
WEB_URL_PROBLEM = "A web source needs an http:// or https:// URL."
CONFIG_KEY_PREFIX = "config:"
CONFIG_REFUSAL = (
    "This source is set in config (SCRAPE_SOURCES), so it cannot be changed or removed here."
)

SourceRoute = Literal[Action.FLAG, Action.IGNORE, Action.REMEMBER]


class Origin(StrEnum):
    """Where a listed source is defined."""

    CONFIG = "config"
    STORED = "stored"


class SourceView(BaseModel):
    """A source as the API lists it. Stored sources have an id, configured ones a key."""

    checked_at: datetime | None
    enabled: bool
    every_minutes: int | None
    id: int | None
    key: str | None
    kind: str
    origin: Origin
    route: str | None
    target: str


class NewSource(BaseModel):
    """A source to check and how often to check it."""

    kind: str = Field(pattern=f"^({'|'.join(KINDS)})$")
    target: str = Field(min_length=1, max_length=2000)
    every_minutes: int = Field(default=DEFAULT_MINUTES, ge=MIN_MINUTES, le=MAX_MINUTES)
    route: SourceRoute | None = None


class SourceChange(BaseModel):
    """The fields of a source that the user can change."""

    enabled: bool | None = None
    every_minutes: int | None = Field(default=None, ge=MIN_MINUTES, le=MAX_MINUTES)
    route: SourceRoute | None = None


def web_url_problem(body: NewSource) -> str | None:
    """Return what is wrong with a web source whose target is not an http or https URL."""
    if body.kind == Web.kind and not body.target.startswith(("http://", "https://")):
        return WEB_URL_PROBLEM
    return None


def source_json(row: DataSource) -> SourceView:
    """Return the public fields of a stored source."""
    return SourceView(
        checked_at=row.checked_at,
        enabled=row.enabled,
        every_minutes=row.every_minutes,
        id=row.id,
        key=None,
        kind=row.kind,
        origin=Origin.STORED,
        route=row.route,
        target=row.target,
    )


def config_key(source: Source) -> str:
    """Return the key that names a configured source in the API."""
    return f"{CONFIG_KEY_PREFIX}{source}"


def config_json(source: Source, checked_at: datetime | None) -> SourceView:
    """Return the public fields of a source that is set in config."""
    return SourceView(
        checked_at=checked_at,
        enabled=True,
        every_minutes=None,
        id=None,
        key=config_key(source),
        kind=source.kind,
        origin=Origin.CONFIG,
        route=None,
        target=source.target,
    )


def create_router(*, store: SourceStore, configured: Sequence[Source] = ()) -> APIRouter:
    """Return the routes that list, add, change, and delete data sources."""
    router = APIRouter(prefix="/api/sources", tags=["sources"])
    config_keys = {config_key(source) for source in configured}

    def stored_id(source_ref: str) -> int:
        """Return the id a path names, refusing configured sources and unknown refs."""
        if source_ref in config_keys:
            raise HTTPException(409, CONFIG_REFUSAL)
        if not source_ref.isascii() or not source_ref.isdigit():
            raise HTTPException(404)
        return int(source_ref)

    @router.get("")
    async def sources() -> list[SourceView]:
        rows = await store.sources()
        stored = {(row.kind, row.target) for row in rows}
        extra = [source for source in configured if (source.kind, source.target) not in stored]
        seen = await store.last_item_at([str(source) for source in extra])
        return [
            *(source_json(row) for row in rows),
            *(config_json(source, seen.get(str(source))) for source in extra),
        ]

    @router.post("", status_code=201)
    async def add(body: NewSource) -> SourceView:
        problem = web_url_problem(body)
        if problem:
            raise HTTPException(422, problem)
        return source_json(
            await store.add(Source(body.kind, body.target), body.every_minutes, body.route)
        )

    @router.patch("/{source_ref:path}")
    async def change(source_ref: str, body: SourceChange) -> SourceView:
        source_id = stored_id(source_ref)
        values = body.model_dump(mode="json", exclude_none=True)
        if "route" in body.model_fields_set:
            values["route"] = body.route
        row = await store.update(source_id, **values)
        if row is None:
            raise HTTPException(404)
        return source_json(row)

    @router.delete("/{source_ref:path}", status_code=204)
    async def remove(source_ref: str) -> None:
        if not await store.delete(stored_id(source_ref)):
            raise HTTPException(404)

    return router
