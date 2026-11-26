import itertools
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any

from pydantic_ai import UsageLimits, models
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, DeltaThinkingCalls, DeltaToolCalls, FunctionModel
from pydantic_ai.toolsets import AbstractToolset

from dash.agent import Engine, build_agent
from dash.agent.classifier import Classification, ToolClassifier
from dash.agent.deps import TurnDeps
from dash.agent.mcp import ServerTools
from dash.agent.policy import ToolPolicy
from dash.artifacts import DEFAULT_HUB, DEFAULT_LIMIT, ArtifactKind
from dash.db import (
    Artifact,
    Authorization,
    Conversation,
    DataSource,
    InboxItem,
    Memory,
    Message,
    TimelineEntry,
    ToolRule,
    WorkspaceMount,
)
from dash.github.api import Installation, NewApp
from dash.github.db import APP, INSTALLATION, PROVIDER
from dash.inbox import APPROVAL, DENY, DISMISSED, EXPIRED, MESSAGE, OPEN, RESOLVED, SUPERSEDED
from dash.modes import DEFAULT_MODE, Mode
from dash.origin import Origin
from dash.router import Action, Decision
from dash.sources.common import Source
from dash.sources.db import SourceFilter

models.ALLOW_MODEL_REQUESTS = False

Chunk = str | DeltaToolCalls | DeltaThinkingCalls

CLIENT_SECRET = "fake-client-secret"  # noqa: S105


class FakeStore:
    """In-memory Store. Distance is 0 for an exact text match, else 1."""

    def __init__(self) -> None:
        self.convs: dict[uuid.UUID, Conversation] = {}
        self.msgs: list[Message] = []
        self.mems: list[Memory] = []
        self.timeline_rows: list[TimelineEntry] = []
        self.routes: dict[str, Action] = {}
        self.histories: dict[uuid.UUID, dict[str, Any]] = {}
        self.mounts: list[WorkspaceMount] = []
        self._ids = itertools.count(1)

    async def conversations(
        self,
        limit: int = 50,
        *,
        origins: Sequence[Origin] = (),
        query: str | None = None,
    ) -> list[Conversation]:
        return [
            c
            for c in self.convs.values()
            if (not origins or c.origin in origins)
            and (query is None or query.lower() in c.title.lower())
        ][:limit]

    async def create_conversation(
        self,
        title: str | None = None,
        *,
        conversation_id: uuid.UUID | None = None,
        mode: Mode = DEFAULT_MODE,
        model: str | None = None,
        origin: Origin = Origin.CHAT,
    ) -> Conversation:
        c = Conversation(
            id=conversation_id or uuid.uuid4(),
            title=title or "New conversation",
            mode=mode.value,
            model=model,
            origin=origin.value,
        )
        c.created_at = c.updated_at = datetime.now(UTC)
        self.convs[c.id] = c
        return c

    async def set_conversation_mode(
        self, conversation_id: uuid.UUID, mode: Mode
    ) -> Conversation | None:
        c = self.convs.get(conversation_id)
        if c is not None:
            c.mode = mode.value
        return c

    async def set_conversation_model(
        self, conversation_id: uuid.UUID, model: str | None
    ) -> Conversation | None:
        c = self.convs.get(conversation_id)
        if c is not None:
            c.model = model
        return c

    async def conversation(self, conversation_id: uuid.UUID) -> Conversation | None:
        return self.convs.get(conversation_id)

    async def delete_conversation(self, conversation_id: uuid.UUID) -> bool:
        if self.convs.pop(conversation_id, None) is None:
            return False
        self.msgs = [m for m in self.msgs if m.conversation_id != conversation_id]
        self.histories.pop(conversation_id, None)
        return True

    async def existing_conversations(self, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
        return {i for i in ids if i in self.convs}

    async def workspace_mounts(self, conversation_id: uuid.UUID) -> list[WorkspaceMount]:
        return [m for m in self.mounts if m.conversation_id == conversation_id]

    async def add_workspace_mount(
        self, conversation_id: uuid.UUID, kind: str, name: str, mode: str
    ) -> None:
        held = next(
            (
                m
                for m in self.mounts
                if (m.conversation_id, m.kind, m.name) == (conversation_id, kind, name)
            ),
            None,
        )
        if held is None:
            self.mounts.append(
                WorkspaceMount(conversation_id=conversation_id, kind=kind, name=name, mode=mode)
            )
        elif held.mode != "rw":
            held.mode = mode

    async def set_workspace_mounts(
        self, conversation_id: uuid.UUID, mounts: Sequence[tuple[str, str, str]]
    ) -> None:
        self.mounts = [m for m in self.mounts if m.conversation_id != conversation_id]
        self.mounts += [
            WorkspaceMount(conversation_id=conversation_id, kind=k, name=n, mode=m)
            for k, n, m in {(k, n): (k, n, m) for k, n, m in mounts}.values()
        ]

    async def messages(self, conversation_id: uuid.UUID) -> list[Message]:
        return [m for m in self.msgs if m.conversation_id == conversation_id]

    async def add_message(
        self,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        events: Sequence[dict[str, Any]] = (),
    ) -> Message:
        m = Message(
            id=next(self._ids),
            conversation_id=conversation_id,
            role=role,
            content=content,
            events=list(events),
        )
        self.msgs.append(m)
        return m

    async def turn_history(self, conversation_id: uuid.UUID) -> dict[str, Any] | None:
        return self.histories.get(conversation_id)

    async def save_turn_history(self, conversation_id: uuid.UUID, state: dict[str, Any]) -> None:
        self.histories[conversation_id] = state

    async def memories(self, limit: int = 200) -> list[Memory]:
        return self.mems[:limit]

    async def memories_since(self, since: datetime, limit: int = 500) -> list[Memory]:
        return [m for m in self.mems if m.created_at > since][:limit]

    async def search_memories(
        self, embedding: Sequence[float], limit: int
    ) -> list[tuple[Memory, float]]:
        hits = [(m, 0.0 if m.embedding == list(embedding) else 1.0) for m in self.mems]
        return sorted(hits, key=lambda h: h[1])[:limit]

    async def add_memory(
        self,
        content: str,
        embedding: Sequence[float],
        source: str = "manual",
        tags: Sequence[str] = (),
    ) -> Memory:
        m = Memory(
            id=next(self._ids),
            content=content,
            embedding=list(embedding),
            source=source,
            tags=list(tags),
            created_at=datetime.now(UTC),
        )
        self.mems.append(m)
        return m

    async def add_timeline(self, job_id: str, kind: str, data: dict[str, Any]) -> None:
        self.timeline_rows.append(
            TimelineEntry(
                id=next(self._ids),
                job_id=job_id,
                kind=kind,
                data=data,
                created_at=datetime.now(UTC),
            )
        )

    async def timeline(self, limit: int = 100) -> list[TimelineEntry]:
        return self.timeline_rows[::-1][:limit]

    async def set_decision(self, job_id: str, decision: Decision) -> None:
        for row in (r for r in self.timeline_rows if r.job_id == job_id):
            for key, value in decision.model_dump(mode="json").items():
                setattr(row, key, value)

    async def source_route(self, source: str) -> Action | None:
        return self.routes.get(source)

    async def delete_memory(self, memory_id: int) -> bool:
        before = len(self.mems)
        self.mems = [m for m in self.mems if m.id != memory_id]
        return len(self.mems) < before


class FakeEmbedder:
    """Every text gets its own fixed vector, so equal texts are distance 0."""

    async def embed(self, text: str) -> list[float]:
        return [float(len(text)), float(sum(map(ord, text)) % 997)]


class FakeExtractor:
    def __init__(self, facts: list[str]) -> None:
        self.facts = facts

    async def extract(self, user: str, assistant: str) -> list[str]:
        return self.facts


class FakeInboxStore:
    """In-memory InboxStore."""

    def __init__(self) -> None:
        self.rows: list[InboxItem] = []
        self.tool_rules: list[ToolRule] = []
        self._ids = itertools.count(1)

    async def add(
        self,
        *,
        kind: str,
        title: str,
        body: str = "",
        data: dict[str, Any],
        conversation_id: uuid.UUID | None,
        job_id: str,
    ) -> InboxItem:
        item = InboxItem(
            id=next(self._ids),
            kind=kind,
            status=OPEN,
            title=title,
            body=body,
            data=data,
            conversation_id=conversation_id,
            job_id=job_id,
            created_at=datetime.now(UTC),
        )
        self.rows.append(item)
        return item

    async def items(self, *, open_only: bool = True, limit: int = 100) -> list[InboxItem]:
        rows = [r for r in self.rows if r.status == OPEN or not open_only]
        return rows[::-1][:limit]

    async def count_open(self) -> int:
        return sum(r.status == OPEN for r in self.rows)

    async def item(self, item_id: int) -> InboxItem | None:
        return next((r for r in self.rows if r.id == item_id), None)

    def _close(self, item: InboxItem, status: str, resolution: dict[str, Any] | None) -> None:
        item.status, item.resolution, item.resolved_at = status, resolution, datetime.now(UTC)

    async def resolve(self, item_id: int, decision: str, reason: str = "") -> InboxItem | None:
        item = await self.item(item_id)
        if item is None or item.kind != APPROVAL or item.status != OPEN:
            return None
        self._close(item, RESOLVED, {"decision": decision, "reason": reason})
        return item

    async def dismiss(self, item_id: int) -> bool:
        item = await self.item(item_id)
        if item is None or item.kind != MESSAGE or item.status != OPEN:
            return False
        self._close(item, DISMISSED, None)
        return True

    async def open_in_turn(self, job_id: str) -> int:
        return sum(
            r.job_id == job_id and r.kind == APPROVAL and r.status == OPEN for r in self.rows
        )

    async def turn_approvals(self, job_id: str) -> list[InboxItem]:
        return [r for r in self.rows if r.job_id == job_id and r.kind == APPROVAL]

    async def conversation_approvals(self, conversation_id: uuid.UUID) -> list[InboxItem]:
        return [r for r in self.rows if r.conversation_id == conversation_id and r.kind == APPROVAL]

    async def supersede(self, conversation_id: uuid.UUID) -> int:
        open_ones = [
            r for r in await self.conversation_approvals(conversation_id) if r.status == OPEN
        ]
        for item in open_ones:
            self._close(item, RESOLVED, {"decision": DENY, "reason": SUPERSEDED})
        return len(open_ones)

    async def expire(self, before: datetime) -> int:
        old = [
            r
            for r in self.rows
            if r.kind == APPROVAL and r.status == OPEN and r.created_at < before
        ]
        for item in old:
            self._close(item, EXPIRED, None)
        return len(old)

    async def add_rule(self, tool: str) -> None:
        if not any(r.tool == tool for r in self.tool_rules):
            self.tool_rules.append(
                ToolRule(id=next(self._ids), tool=tool, args={}, created_at=datetime.now(UTC))
            )

    async def rules(self) -> list[ToolRule]:
        return list(self.tool_rules)

    async def delete_rule(self, rule_id: int) -> bool:
        before = len(self.tool_rules)
        self.tool_rules = [r for r in self.tool_rules if r.id != rule_id]
        return len(self.tool_rules) < before


class FakeClassifier:
    """A classifier that answers with a set verdict, or raises, and records what it was asked."""

    def __init__(
        self, verdict: Classification | None = None, fail: Exception | None = None
    ) -> None:
        self.verdict = verdict
        self.fail = fail
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def classify(self, tool: str, args: dict[str, Any]) -> Classification:
        """Record the call, then raise the set failure or return the set verdict."""
        self.asked.append((tool, args))
        if self.fail is not None:
            raise self.fail
        if self.verdict is None:
            raise RuntimeError("no verdict set")
        return self.verdict


class ScriptedModel:
    """A model that streams one scripted response per request and records what it was sent."""

    def __init__(self, *responses: list[Chunk], fail: bool = False) -> None:
        self.responses = list(responses)
        self.fail = fail
        self.requests: list[list[ModelMessage]] = []
        self.infos: list[AgentInfo] = []

    async def stream(self, messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[Chunk]:
        """Yield the next scripted response, then fail if told to."""
        self.requests.append(list(messages))
        self.infos.append(info)
        for chunk in self.responses.pop(0) if self.responses else ["ok"]:
            yield chunk
        if self.fail:
            raise RuntimeError("upstream down")

    def engine(
        self,
        toolsets: Sequence[AbstractToolset[TurnDeps]] = (),
        limits: UsageLimits | None = None,
        *,
        policy: ToolPolicy | None = None,
        servers: Sequence[ServerTools] = (),
        classifier: ToolClassifier | None = None,
    ) -> Engine:
        """Return an engine that answers with this model."""
        model = FunctionModel(stream_function=self.stream)
        agent = build_agent(model, toolsets=toolsets, policy=policy, classifier=classifier)
        return Engine(
            agent, limits or UsageLimits(), servers=servers, policy=policy, classifier=classifier
        )


class FakeGitHubStore:
    """An in-memory GitHubStore."""

    def __init__(self) -> None:
        self.rows: list[Authorization] = []
        self._ids = itertools.count(1)

    async def apps(self) -> list[Authorization]:
        """Return every stored app."""
        return [r for r in self.rows if r.kind == APP]

    async def installations(self) -> list[Authorization]:
        """Return every stored installation."""
        return [r for r in self.rows if r.kind == INSTALLATION]

    async def save_app(self, app: NewApp) -> Authorization:
        """Store the given app and return its row."""
        row = Authorization(
            id=next(self._ids),
            provider=PROVIDER,
            kind=APP,
            external_id=str(app.id),
            account=app.owner,
            details={
                "slug": app.slug,
                "name": app.name,
                "html_url": app.html_url,
                "client_id": app.client_id,
            },
            secrets={"pem": app.pem, "client_secret": app.client_secret},
        )
        self.rows.append(row)
        return row

    async def save_installations(
        self, app: Authorization, installations: Sequence[Installation]
    ) -> None:
        """Replace the installations of the given app."""
        self.rows = [r for r in self.rows if r.parent_id != app.id] + [
            Authorization(
                id=next(self._ids),
                provider=PROVIDER,
                kind=INSTALLATION,
                external_id=str(i.id),
                parent_id=app.id,
                account=i.account,
                details={"html_url": i.html_url},
                secrets={},
            )
            for i in installations
        ]

    async def delete_app(self, app_id: int) -> bool:
        """Delete the given app and its installations. Return True if it existed."""
        before = len(self.rows)
        self.rows = [r for r in self.rows if app_id not in (r.id, r.parent_id)]
        return len(self.rows) < before


class FakeGitHubApi:
    """A GitHub API that returns fixed apps and installations."""

    def __init__(self, installations: list[Installation]) -> None:
        self.installs = installations
        self.codes: list[str] = []

    async def convert_manifest(self, code: str) -> NewApp:
        """Return a fixed new app for the given code."""
        self.codes.append(code)
        return NewApp(
            id=123,
            slug="dash-test",
            name="dash test",
            owner="octocat",
            html_url="https://github.com/apps/dash-test",
            client_id="Iv1.abc",
            client_secret=CLIENT_SECRET,
            webhook_secret=None,
            pem="fake-pem",
        )

    async def installations(self, app: Authorization) -> list[Installation]:
        """Return the fixed installations."""
        return self.installs


class FakeSourceStore:
    """In-memory SourceStore."""

    def __init__(self) -> None:
        self.rows: dict[int, DataSource] = {}
        self.item_at: dict[str, datetime] = {}
        self._ids = itertools.count(1)

    async def sources(self) -> list[DataSource]:
        return list(self.rows.values())

    async def page(self, where: SourceFilter, after_id: int, limit: int) -> list[DataSource]:
        matching = [r for r in sorted(self.rows.values(), key=lambda r: r.id) if r.id > after_id]
        return [r for r in matching if self._keeps(where, r)][:limit]

    async def count(self, where: SourceFilter) -> int:
        return sum(self._keeps(where, r) for r in self.rows.values())

    @staticmethod
    def _keeps(where: SourceFilter, row: DataSource) -> bool:
        return (
            where.kind in (None, row.kind)
            and where.enabled in (None, row.enabled)
            and (where.contains is None or where.contains.casefold() in row.target.casefold())
        )

    async def last_item_at(self, specs: Sequence[str]) -> dict[str, datetime]:
        return {spec: self.item_at[spec] for spec in specs if spec in self.item_at}

    async def add(self, source: Source, every_minutes: int, route: str | None = None) -> DataSource:
        existing = next(
            (r for r in self.rows.values() if (r.kind, r.target) == (source.kind, source.target)),
            None,
        )
        row = existing or DataSource(id=next(self._ids), kind=source.kind, target=source.target)
        row.every_minutes, row.enabled = every_minutes, True
        row.route = route or row.route
        self.rows[row.id] = row
        return row

    async def update(self, source_id: int, **values: Any) -> DataSource | None:
        row = self.rows.get(source_id)
        for key, value in values.items() if row else ():
            setattr(row, key, value)
        return row

    async def delete(self, source_id: int) -> bool:
        return self.rows.pop(source_id, None) is not None


class FakeArtifactStore:
    """In-memory metadata-only ArtifactStore."""

    def __init__(self) -> None:
        self.rows: dict[str, Artifact] = {}

    async def list(
        self,
        *,
        conversation_id: uuid.UUID | None = None,
        kind: ArtifactKind | None = None,
        query: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[Artifact]:
        rows = sorted(self.rows.values(), key=lambda r: (r.updated_at, r.id), reverse=True)
        needle = query.strip().lower() if query else ""
        return [
            r
            for r in rows
            if (conversation_id is None or r.conversation_id == conversation_id)
            and (kind is None or r.kind == kind.value)
            and (not needle or needle in r.title.lower() or needle in r.id.lower())
        ][:limit]

    async def get(self, artifact_id: str) -> Artifact | None:
        return self.rows.get(artifact_id)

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
        self.rows[artifact_id] = row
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
        row = self.rows.get(artifact_id)
        if row is None:
            return None
        row.current_version = current_version
        row.updated_at = datetime.now(UTC)
        if title is not None:
            row.title = title
        if kind is not None:
            row.kind = kind.value
        if language is not None:
            row.language = language
        return row

    async def update_title(self, artifact_id: str, title: str) -> Artifact | None:
        row = self.rows.get(artifact_id)
        if row is not None:
            row.title = title
            row.updated_at = datetime.now(UTC)
        return row

    async def delete(self, artifact_id: str) -> Artifact | None:
        return self.rows.pop(artifact_id, None)
