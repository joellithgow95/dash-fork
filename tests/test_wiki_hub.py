import asyncio
import subprocess
import uuid
from pathlib import Path
from typing import cast

import fakeredis
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai import CancellationToken, Conversation, DeferredToolResults
from pydantic_ai.models import Model

from dash.agent import Turn
from dash.agent.deps import TurnDeps
from dash.agent.engine import OnDelta
from dash.agent.hubs import Workspaces
from dash.agent.sandbox import CommandResult
from dash.agent.workspace import Profile, Roots, setup_script
from dash.catalog import Catalog
from dash.db import Store
from dash.files.service import GitReader, allowed_hubs
from dash.inbox.db import InboxStore
from dash.nango import Nango
from dash.queue import DREAM, Job, Queue
from dash.web import create_app
from dash.wiki import SCHEMA, WIKI_READ, WIKI_WRITE, Wiki, lint, with_wiki
from dash.worker import Worker
from tests.fakes import FakeEmbedder, FakeExtractor, FakeInboxStore, FakeStore, ScriptedModel


class LocalSandbox:
    """Runs sandbox commands in a local shell rooted under `tmp_path`."""

    def __init__(self, tmp_path: Path) -> None:
        self.roots = Roots(
            hubs=str(tmp_path / "hubs"),
            mirrors=str(tmp_path / "mirrors"),
            sessions=str(tmp_path / "sessions"),
            shared=str(tmp_path / "shared"),
        )

    async def _exec(
        self, command: str, *, session: str, profile: Profile, stdin: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        setup = setup_script(session, profile, self.roots)
        session_path = Path(self.roots.sessions) / session
        full = f"{setup} && cd {session_path} && {command}"
        process = await asyncio.create_subprocess_exec(
            "sh",
            "-c",
            full,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate(stdin)
        return process.returncode or 0, stdout, stderr

    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult:
        code, stdout, stderr = await self._exec(command, session=session, profile=profile)
        return CommandResult(exit_code=code, output=(stdout + stderr).decode(errors="replace"))

    async def run_raw(
        self, command: str, *, session: str, profile: Profile, stdin: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        return await self._exec(command, session=session, profile=profile, stdin=stdin)

    async def write_file(
        self, path: str, data: bytes, *, session: str, profile: Profile, max_bytes: int
    ) -> None:
        assert len(data) <= max_bytes
        target = Path(self.roots.sessions) / session / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(cwd), *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_reserved_hub_names_are_refused_in_catalog_and_mount_hub(tmp_path: Path) -> None:
    for reserved in ("wiki", "artifacts"):
        with pytest.raises(ValidationError, match="reserved"):
            Catalog.parse(f'{{"hubs": [{{"name": "{reserved}"}}]}}')

    ws = Workspaces(Catalog(), cast("Store", FakeStore()), LocalSandbox(tmp_path), {})
    assert "built in" in asyncio.run(ws.mount_hub(uuid.uuid4(), "wiki", writable=False))
    assert "built in" in asyncio.run(ws.mount_hub(uuid.uuid4(), "artifacts", writable=True))


async def test_seeding_wiki_hub_fresh_and_moving_legacy_repo(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    wiki = Wiki(sandbox, roots=sandbox.roots)

    await wiki.ensure()
    bare = tmp_path / "hubs/wiki.git"
    assert bare.is_dir()
    assert git(bare, "ls-tree", "--name-only", "main").splitlines() == ["WIKI.md", "_index.md"]
    assert git(bare, "config", "receive.denyNonFastForwards") == "true"
    assert git(bare, "config", "receive.denyDeletes") == "true"

    legacy_root = tmp_path / "legacy"
    legacy_sandbox = LocalSandbox(legacy_root)
    old = legacy_root / "shared/wiki"
    old.mkdir(parents=True)
    git(old, "init", "-q", "-b", "main")
    git(old, "config", "user.name", "t")
    git(old, "config", "user.email", "t@t")
    (old / "oakland.md").write_text("# Oakland\n")
    git(old, "add", "oakland.md")
    git(old, "commit", "-qm", "original history")
    old_sha = git(old, "rev-parse", "HEAD")

    await Wiki(legacy_sandbox, roots=legacy_sandbox.roots).ensure()
    migrated_bare = legacy_root / "hubs/wiki.git"
    assert git(migrated_bare, "rev-parse", "main") == old_sha
    assert not old.exists()
    assert (legacy_root / "shared/wiki.moved").is_dir()


async def test_chat_wiki_refreshes_atomically_when_head_advances(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    wiki = Wiki(sandbox, roots=sandbox.roots)
    await wiki.ensure()

    session = str(uuid.uuid4())
    assert "Index" in await wiki.read("_index", session=session)
    assert "No page named" in await wiki.read("../etc/passwd", session=session)
    assert "No page named" in await wiki.read("oakland", session=session)

    dream_session = str(uuid.uuid4())
    await wiki.prepare_dream(dream_session)
    dream_dir = tmp_path / "sessions" / dream_session / "wiki"
    (dream_dir / "oakland.md").write_text(
        "---\nname: oakland\ndescription: Home city\n---\n# Home\nLives in Oakland.\n"
    )
    (dream_dir / "_index.md").write_text("# Index\n- [[oakland]] — Home city\n")
    published = await wiki.publish_dream(dream_session, "dream: add oakland")
    assert published.pushed is True
    assert published.problems == []
    assert "oakland.md" in published.stat

    assert "Lives in Oakland." in await wiki.read("oakland", session=session)
    assert "oakland.md" in await wiki.search("Oakland", session=session)
    assert not ((tmp_path / "sessions" / session / "wiki/oakland.md").stat().st_mode & 0o222)


async def test_large_wiki_over_20k_chars_lints_cleanly(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    wiki = Wiki(sandbox, roots=sandbox.roots)
    await wiki.ensure()
    session = str(uuid.uuid4())
    await wiki.prepare_dream(session)
    dream_dir = tmp_path / "sessions" / session / "wiki"

    index_lines = ["# Index"]
    for i in range(10):
        name = f"topic-{i}"
        body = f"---\nname: {name}\ndescription: Topic {i}\n---\n# Topic {i}\n" + ("fact\n" * 600)
        (dream_dir / f"{name}.md").write_text(body)
        index_lines.append(f"- [[{name}]] — Topic {i}")
    (dream_dir / "_index.md").write_text("\n".join(index_lines) + "\n")

    result = await wiki.publish_dream(session, "dream: large wiki")
    assert result.pushed is True
    assert result.problems == []
    assert sum(p.stat().st_size for p in dream_dir.glob("*.md")) > 25_000


async def test_conflicting_dream_keeps_hub_and_does_not_move_dream_since(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    wiki = Wiki(sandbox, roots=sandbox.roots)
    await wiki.ensure()

    seed_session = str(uuid.uuid4())
    await wiki.prepare_dream(seed_session)
    seed_dir = tmp_path / "sessions" / seed_session / "wiki"
    (seed_dir / "city.md").write_text("---\nname: city\ndescription: City\n---\nLine 1\n")
    (seed_dir / "_index.md").write_text("# Index\n- [[city]] — City\n")
    assert (await wiki.publish_dream(seed_session, "seed city")).pushed is True

    store, inbox = FakeStore(), FakeInboxStore()
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    conv = await store.create_conversation("Chat about city")
    await store.add_message(conv.id, "user", "Moved to Seattle")

    async def edit_conflicting() -> None:
        other = str(uuid.uuid4())
        await wiki.prepare_dream(other)
        other_dir = tmp_path / "sessions" / other / "wiki"
        (other_dir / "city.md").write_text(
            "---\nname: city\ndescription: City\n---\nLine 1: Portland\n"
        )
        assert (await wiki.publish_dream(other, "other writer")).pushed is True

    class ConflictingDreamAgent:
        async def run(
            self,
            conversation: Conversation,
            prompt: str | None,
            *,
            deps: TurnDeps,
            instructions: str | None,
            on_delta: OnDelta,
            cancel: CancellationToken,
            answers: DeferredToolResults | None = None,
            model: Model | str | None = None,
        ) -> Turn:
            dream_dir = tmp_path / "sessions" / str(deps.conversation_id) / "wiki"
            (dream_dir / "city.md").write_text(
                "---\nname: city\ndescription: City\n---\nLine 1: Seattle\n"
            )
            await edit_conflicting()
            return Turn(conversation=conversation)

    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=queue,
        agent=ScriptedModel(["ok"]).engine(),
        dream_agent=ConflictingDreamAgent(),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        wiki=wiki,
    )
    await worker.handle(Job("1-0", "d1", kind=DREAM))

    assert await queue.dream_since() is None
    assert len(inbox.rows) == 1
    assert "conflicted" in inbox.rows[0].title.lower()
    assert "city.md" in inbox.rows[0].body
    assert "Portland" in await wiki.read("city", session=str(uuid.uuid4()))


async def test_wiki_api_reads_from_files_service_and_handles_off_and_503(tmp_path: Path) -> None:
    sandbox = LocalSandbox(tmp_path)
    wiki = Wiki(sandbox, roots=sandbox.roots)
    await wiki.ensure()
    dream_session = str(uuid.uuid4())
    await wiki.prepare_dream(dream_session)
    dream_dir = tmp_path / "sessions" / dream_session / "wiki"
    (dream_dir / "oakland.md").write_text(
        "---\nname: oakland\ndescription: Home\n---\n# Home\nLives in Oakland.\n"
    )
    (dream_dir / "_index.md").write_text("- [[oakland]] — Home\n")
    await wiki.publish_dream(dream_session, "add oakland")

    reader = GitReader(tmp_path / "hubs", allowed_hubs(Catalog()))
    app = create_app(
        store=cast("Store", FakeStore()),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
        files=reader,
        wiki_enabled=True,
    )
    client = TestClient(app)

    listed = client.get("/api/wiki").json()
    assert [(p["name"], p["title"]) for p in listed] == [("_index", "_index"), ("oakland", "Home")]
    detail = client.get("/api/wiki/oakland").json()
    assert detail["title"] == "Home"
    assert "Lives in Oakland." in detail["content"]
    assert client.get("/api/wiki/missing").status_code == 404
    assert client.get("/api/wiki/bad.name").status_code == 404

    off_client = TestClient(
        create_app(
            store=cast("Store", FakeStore()),
            queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
            embedder=FakeEmbedder(),
            nango=Nango("http://nango.invalid", ""),
            files=reader,
            wiki_enabled=False,
        )
    )
    assert off_client.get("/api/wiki").json() == []
    assert off_client.get("/api/wiki/oakland").status_code == 404

    no_files_client = TestClient(
        create_app(
            store=cast("Store", FakeStore()),
            queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
            embedder=FakeEmbedder(),
            nango=Nango("http://nango.invalid", ""),
            files=None,
            wiki_enabled=True,
        )
    )
    assert no_files_client.get("/api/wiki").status_code == 503
    assert len(SCHEMA) > 0
    assert with_wiki({})["default"].mounts == [WIKI_READ]
    assert with_wiki({})["dream"].mounts == [WIKI_WRITE]
    assert lint({"_index.md": "# Index\n"}) == []
