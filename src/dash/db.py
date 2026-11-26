import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Self, cast

from alembic import command
from alembic.config import Config
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    Text,
    UniqueConstraint,
    case,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID, insert
from sqlalchemy.engine import CursorResult, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from dash.modes import DEFAULT_MODE, Mode
from dash.origin import Origin
from dash.router import Action, Decision

MIGRATIONS = Path(__file__).parent / "migrations"

# Titan Text Embeddings v2 at its default size. Changing it needs a migration and a re-embed.
EMBED_DIM = 1024


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(Text, default="New conversation")
    mode: Mapped[str] = mapped_column(
        Text, default=DEFAULT_MODE.value, server_default=DEFAULT_MODE.value
    )
    model: Mapped[str | None] = mapped_column(Text, default=None)
    origin: Mapped[str] = mapped_column(
        Text, default=Origin.CHAT.value, server_default=Origin.CHAT.value
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    # The ordered stream behind an assistant reply: text, reasoning, tool, status, memories.
    events: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TurnHistory(Base):
    """The agent's stored turns for one conversation: messages, usage and pending tool calls."""

    __tablename__ = "turn_history"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class InboxItem(Base):
    """Something the agent left for the person: an approval to answer, or a message."""

    __tablename__ = "inbox_items"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="open", index=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[str] = mapped_column(Text, default="", index=True)
    resolution: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ToolRule(Base):
    """A tool a person allowed to run without asking again. `args` stays empty."""

    __tablename__ = "tool_rules"
    __table_args__ = (UniqueConstraint("tool", "args"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tool: Mapped[str] = mapped_column(Text)
    args: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Memory(Base):
    __tablename__ = "memories"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))
    source: Mapped[str] = mapped_column(Text, default="manual")
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Authorization(Base):
    """A credential set for an external provider, such as a GitHub App or installation."""

    __tablename__ = "authorizations"
    __table_args__ = (UniqueConstraint("provider", "kind", "external_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    provider: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("authorizations.id", ondelete="CASCADE"), index=True
    )
    account: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    secrets: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TimelineEntry(Base):
    """One inbound job, recorded by the worker as it picks the job up."""

    __tablename__ = "timeline"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    action: Mapped[str | None] = mapped_column(Text, default=None)
    routed_by: Mapped[str | None] = mapped_column(Text, default=None)
    confidence: Mapped[float | None] = mapped_column(Float, default=None)
    reason: Mapped[str | None] = mapped_column(Text, default=None)


class DataSource(Base):
    """A source that `dash scrape` checks for updates on a schedule."""

    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("kind", "target"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(Text)
    every_minutes: Mapped[int] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    route: Mapped[str | None] = mapped_column(Text, default=None)


class WorkspaceMount(Base):
    """A hub or repository a conversation has loaded into its workspace."""

    __tablename__ = "workspace_mounts"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    mode: Mapped[str] = mapped_column(Text, default="ro")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Artifact(Base):
    """Metadata for a durable, git-backed artifact stored in a hub."""

    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text, default=None)
    current_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    hub: Mapped[str] = mapped_column(Text, default="artifacts", server_default="artifacts")
    path: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


def async_url(url: str) -> str:
    # Most tooling hands out postgresql:// DSNs; SQLAlchemy needs the driver named.
    return make_url(url).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    # Passed via attributes, not set_main_option, so a `%` in the password isn't interpolated.
    config.attributes["url"] = async_url(url)
    return config


def migrate(url: str) -> None:
    """Upgrade to head. Blocking, and runs its own event loop: call via `asyncio.to_thread`."""
    command.upgrade(alembic_config(url), "head")


class Store:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._session = async_sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def from_url(cls, url: str) -> Self:
        # Lazy: no connection is made until the first query.
        return cls(create_async_engine(async_url(url), pool_size=5, pool_pre_ping=True))

    @classmethod
    @asynccontextmanager
    async def connect(cls, url: str) -> AsyncGenerator[Self]:
        store = cls.from_url(url)
        try:
            yield store
        finally:
            await store.close()

    @property
    def sessions(self) -> async_sessionmaker[AsyncSession]:
        """Return the session factory for feature stores that share this engine."""
        return self._session

    async def close(self) -> None:
        await self._engine.dispose()

    async def conversations(
        self,
        limit: int = 50,
        *,
        origins: Sequence[Origin] = (),
        query: str | None = None,
    ) -> Sequence[Conversation]:
        """Return the most recently active conversations, narrowed by origin and title."""
        statement = select(Conversation).order_by(Conversation.updated_at.desc()).limit(limit)
        if origins:
            statement = statement.where(Conversation.origin.in_([o.value for o in origins]))
        if query is not None:
            statement = statement.where(Conversation.title.icontains(query, autoescape=True))
        async with self._session() as session:
            rows = await session.scalars(statement)
            return rows.all()

    async def create_conversation(
        self,
        title: str | None = None,
        *,
        conversation_id: uuid.UUID | None = None,
        mode: Mode = DEFAULT_MODE,
        model: str | None = None,
        origin: Origin = Origin.CHAT,
    ) -> Conversation:
        conversation = Conversation(
            id=conversation_id or uuid.uuid4(),
            title=title or "New conversation",
            mode=mode.value,
            model=model,
            origin=origin.value,
        )
        async with self._session() as session, session.begin():
            session.add(conversation)
        return conversation

    async def conversation(self, conversation_id: uuid.UUID) -> Conversation | None:
        async with self._session() as session:
            return await session.get(Conversation, conversation_id)

    async def set_conversation_mode(
        self, conversation_id: uuid.UUID, mode: Mode
    ) -> Conversation | None:
        """Set the mode of the given conversation and return it, or None if there is none."""
        async with self._session() as session, session.begin():
            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.mode = mode.value
            return conversation

    async def set_conversation_model(
        self, conversation_id: uuid.UUID, model: str | None
    ) -> Conversation | None:
        """Set the model of the given conversation and return it, or None if there is none."""
        async with self._session() as session, session.begin():
            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.model = model
            return conversation

    async def delete_conversation(self, conversation_id: uuid.UUID) -> bool:
        """Delete a conversation; its messages go with it via ON DELETE CASCADE."""
        async with self._session() as session, session.begin():
            result = await session.execute(
                delete(Conversation).where(Conversation.id == conversation_id)
            )
            return bool(cast("CursorResult[Any]", result).rowcount)

    async def existing_conversations(self, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
        """Return which of the given ids are conversations."""
        if not ids:
            return set()
        async with self._session() as session:
            rows = await session.scalars(select(Conversation.id).where(Conversation.id.in_(ids)))
            return set(rows.all())

    async def messages(self, conversation_id: uuid.UUID) -> Sequence[Message]:
        async with self._session() as session:
            rows = await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id)
            )
            return rows.all()

    async def add_message(
        self,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        events: Sequence[dict[str, Any]] = (),
    ) -> Message:
        message = Message(
            conversation_id=conversation_id, role=role, content=content, events=list(events)
        )
        async with self._session() as session, session.begin():
            session.add(message)
            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.updated_at = func.now()
                # The first user message names the conversation.
                if role == "user" and conversation.title == "New conversation":
                    conversation.title = content.strip().splitlines()[0][:80] or conversation.title
        return message

    async def turn_history(self, conversation_id: uuid.UUID) -> dict[str, Any] | None:
        """Return the stored turn history of the given conversation, if it has one."""
        async with self._session() as session:
            row = await session.get(TurnHistory, conversation_id)
            return row.state if row else None

    async def save_turn_history(self, conversation_id: uuid.UUID, state: dict[str, Any]) -> None:
        """Store the given turn history for the conversation, replacing any earlier one."""
        statement = insert(TurnHistory).values(conversation_id=conversation_id, state=state)
        statement = statement.on_conflict_do_update(
            index_elements=[TurnHistory.conversation_id],
            set_={"state": statement.excluded.state, "updated_at": func.now()},
        )
        async with self._session() as session, session.begin():
            await session.execute(statement)

    async def memories(self, limit: int = 200) -> Sequence[Memory]:
        async with self._session() as session:
            rows = await session.scalars(
                select(Memory).order_by(Memory.created_at.desc()).limit(limit)
            )
            return rows.all()

    async def memories_since(self, since: datetime, limit: int) -> Sequence[Memory]:
        """Return up to `limit` memories added after `since`, newest first."""
        async with self._session() as session:
            rows = await session.scalars(
                select(Memory)
                .where(Memory.created_at > since)
                .order_by(Memory.created_at.desc())
                .limit(limit)
            )
            return rows.all()

    async def search_memories(
        self, embedding: Sequence[float], limit: int
    ) -> list[tuple[Memory, float]]:
        """Nearest memories by cosine distance (0 = same, 2 = opposite)."""
        distance = Memory.embedding.cosine_distance(embedding)
        async with self._session() as session:
            rows = await session.execute(
                select(Memory, distance.label("distance")).order_by(distance).limit(limit)
            )
            return [(memory, float(dist)) for memory, dist in rows.tuples().all()]

    async def add_memory(
        self,
        content: str,
        embedding: Sequence[float],
        source: str = "manual",
        tags: Sequence[str] = (),
    ) -> Memory:
        memory = Memory(content=content, embedding=list(embedding), source=source, tags=list(tags))
        async with self._session() as session, session.begin():
            session.add(memory)
        return memory

    async def add_timeline(self, job_id: str, kind: str, data: dict[str, Any]) -> None:
        async with self._session() as session, session.begin():
            session.add(TimelineEntry(job_id=job_id, kind=kind, data=data))

    async def set_decision(self, job_id: str, decision: Decision) -> None:
        """Record the routing decision on the job's timeline entry."""
        async with self._session() as session, session.begin():
            await session.execute(
                update(TimelineEntry)
                .where(TimelineEntry.job_id == job_id)
                .values(decision.model_dump(mode="json"))
            )

    async def source_route(self, source: str) -> Action | None:
        """Return the fixed route of the source an item came from, if it has one."""
        kind, _, target = source.partition(":")
        async with self._session() as session:
            route = await session.scalar(
                select(DataSource.route).where(DataSource.kind == kind, DataSource.target == target)
            )
        return Action(route) if route else None

    async def timeline(self, limit: int = 100) -> Sequence[TimelineEntry]:
        async with self._session() as session:
            rows = await session.scalars(
                select(TimelineEntry).order_by(TimelineEntry.id.desc()).limit(limit)
            )
            return rows.all()

    async def delete_memory(self, memory_id: int) -> bool:
        async with self._session() as session, session.begin():
            result = await session.execute(delete(Memory).where(Memory.id == memory_id))
            return bool(cast("CursorResult[Any]", result).rowcount)

    async def workspace_mounts(self, conversation_id: uuid.UUID) -> Sequence[WorkspaceMount]:
        """Return the hubs and repositories the conversation has loaded, oldest first."""
        async with self._session() as session:
            rows = await session.scalars(
                select(WorkspaceMount)
                .where(WorkspaceMount.conversation_id == conversation_id)
                .order_by(WorkspaceMount.created_at, WorkspaceMount.kind, WorkspaceMount.name)
            )
            return rows.all()

    async def add_workspace_mount(
        self, conversation_id: uuid.UUID, kind: str, name: str, mode: str
    ) -> None:
        """Load a hub or repository, keeping it writable if it already was."""
        stmt = insert(WorkspaceMount).values(
            conversation_id=conversation_id, kind=kind, name=name, mode=mode
        )
        keep = case((WorkspaceMount.mode == "rw", "rw"), else_=stmt.excluded.mode)
        stmt = stmt.on_conflict_do_update(
            index_elements=[
                WorkspaceMount.conversation_id,
                WorkspaceMount.kind,
                WorkspaceMount.name,
            ],
            set_={"mode": keep},
        )
        async with self._session() as session, session.begin():
            await session.execute(stmt)

    async def set_workspace_mounts(
        self, conversation_id: uuid.UUID, mounts: Sequence[tuple[str, str, str]]
    ) -> None:
        """Replace what the conversation has loaded with the given (kind, name, mode) tuples."""
        rows = [
            {"conversation_id": conversation_id, "kind": kind, "name": name, "mode": mode}
            for kind, name, mode in {(k, n): (k, n, m) for k, n, m in mounts}.values()
        ]
        async with self._session() as session, session.begin():
            await session.execute(
                delete(WorkspaceMount).where(WorkspaceMount.conversation_id == conversation_id)
            )
            if rows:
                await session.execute(insert(WorkspaceMount), rows)
