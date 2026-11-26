import asyncio
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import fakeredis
import pytest

from dash.agent.sandbox import CommandResult
from dash.agent.workspace import (
    CLEANUP_BATCH,
    SESSIONS_ROOT,
    Mount,
    Profile,
    Roots,
    remove_sessions_script,
    session_ids,
    sessions_script,
    setup_script,
)
from dash.db import Store
from dash.inbox.db import InboxStore
from dash.queue import Queue
from dash.worker import RECONCILE_SECONDS, Worker
from tests.fakes import FakeEmbedder, FakeExtractor, FakeInboxStore, FakeStore, ScriptedModel

NOW = datetime(2026, 11, 9, 12, tzinfo=UTC)
GITHUB = "https://github.com/acme/app"
SHARED_RW = Mount(kind="shared", mode="rw", path="shared/notes", source="notes")
REPO_RO = Mount(kind="git", mode="ro", path="repos/app", ref="main", source="acme/app")


def run(script: str) -> subprocess.CompletedProcess[str]:
    """Run a shell script in a test."""
    return subprocess.run(  # noqa: S603
        ["sh", "-c", script],  # noqa: S607
        check=False,
        capture_output=True,
        text=True,
    )


def roots(tmp_path: Path) -> Roots:
    """Return sandbox roots placed under `tmp_path`."""
    return Roots(
        hubs=str(tmp_path / "hubs"),
        mirrors=str(tmp_path / "mirrors"),
        sessions=str(tmp_path / "sessions"),
        shared=str(tmp_path / "shared"),
    )


def make_origin(tmp_path: Path) -> Path:
    """Create a local git repository that stands in for GitHub."""
    origin = tmp_path / "origin"
    origin.mkdir()
    (origin / "f.txt").write_text("x")
    assert (
        run(
            f"git -C {origin} init -q -b main && git -C {origin} add . && "
            f"git -C {origin} -c user.name=t -c user.email=t@t commit -qm init"
        ).returncode
        == 0
    )
    return origin


class ShellRunner:
    """Runs sandbox commands in a local shell, with the sessions root moved under `tmp_path`."""

    def __init__(self, tmp_path: Path) -> None:
        self.sessions = str(tmp_path / "sessions")
        self.ran: list[str] = []

    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult:
        self.ran.append(command)
        process = await asyncio.create_subprocess_exec(
            "sh",
            "-c",
            command.replace(SESSIONS_ROOT, self.sessions),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await process.communicate()
        return CommandResult(exit_code=process.returncode, output=out.decode())


class StubRunner:
    """Answers every command with the same result and counts them."""

    def __init__(self, exit_code: int = 0, output: str = "") -> None:
        self.result = CommandResult(exit_code=exit_code, output=output)
        self.calls = 0

    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult:
        self.calls += 1
        return self.result


def worker(store: FakeStore, sandbox: ShellRunner | StubRunner | None) -> Worker:
    return Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", FakeInboxStore()),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        agent=ScriptedModel().engine(),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        sandbox=sandbox,
    )


def make_session(tmp_path: Path, session: uuid.UUID | str, *, old: bool = True) -> Path:
    """Create a session directory with a file in it, last changed long ago if `old`."""
    directory = tmp_path / "sessions" / str(session)
    directory.mkdir(parents=True)
    (directory / "f.txt").write_text("x")
    if old:
        run(f"touch -t 200001010000 {directory}")
    return directory


def modes(tmp_path: Path) -> dict[str, int]:
    """Return the permission bits of every path under the shared root."""
    return {str(path): path.stat().st_mode for path in (tmp_path / "shared").rglob("*")}


def test_only_canonical_session_ids_are_listed() -> None:
    first = uuid.uuid4()

    ids = session_ids(f"{first}\nwiki\n{str(first).upper()}\n.hidden\ncleanup\n")

    assert ids == [first]


def test_a_removal_script_names_each_session_by_its_uuid() -> None:
    session = uuid.uuid4()

    script = remove_sessions_script([session])

    assert f"{SESSIONS_ROOT}/{session}" in script


def test_a_frozen_orphan_is_removed_and_what_it_links_to_is_not(tmp_path: Path) -> None:
    origin = make_origin(tmp_path)
    session = uuid.uuid4()
    mounts = [REPO_RO, SHARED_RW]
    script = setup_script(str(session), Profile(mounts=mounts), roots(tmp_path))
    assert run(script.replace(GITHUB, str(origin))).returncode == 0
    (tmp_path / "shared/notes/keep.txt").write_text("shared")
    directory = tmp_path / "sessions" / str(session)
    assert not (directory / "repos/app/f.txt").stat().st_mode & 0o222
    before = modes(tmp_path)
    run(f"touch -t 200001010000 {directory}")

    result = run(remove_sessions_script([session], roots(tmp_path)))

    assert result.stdout == f"removed {session}\n"
    assert not directory.exists()
    assert (tmp_path / "shared/notes/keep.txt").read_text() == "shared"
    assert modes(tmp_path) == before


def test_a_link_out_of_a_session_is_removed_without_entering_it(tmp_path: Path) -> None:
    session = uuid.uuid4()
    outside = tmp_path / "outside"
    (outside / "sub").mkdir(parents=True)
    (outside / "sub/f").write_text("x")
    run(f"chmod a-w {outside / 'sub'}")
    directory = make_session(tmp_path, session)
    (directory / "link").symlink_to(outside)
    run(f"touch -t 200001010000 {directory}")

    result = run(remove_sessions_script([session], roots(tmp_path)))

    assert result.returncode == 0
    assert not directory.exists()
    assert (outside / "sub/f").read_text() == "x"
    assert not (outside / "sub").stat().st_mode & 0o222


def test_a_session_that_is_itself_a_link_is_left_alone(tmp_path: Path) -> None:
    session = uuid.uuid4()
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "f").write_text("x")
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / str(session)).symlink_to(target)

    run(remove_sessions_script([session], roots(tmp_path)))

    assert (target / "f").exists()
    assert run(sessions_script(roots(tmp_path))).stdout == ""


def test_the_listing_skips_young_hidden_and_plain_entries(tmp_path: Path) -> None:
    old, young = uuid.uuid4(), uuid.uuid4()
    make_session(tmp_path, old)
    make_session(tmp_path, young, old=False)
    make_session(tmp_path, ".building.123")
    make_session(tmp_path, "wiki")
    (tmp_path / "sessions/file.txt").write_text("x")

    names = run(sessions_script(roots(tmp_path))).stdout.split()

    assert sorted(names) == sorted([str(old), "wiki"])


def test_listing_a_missing_root_is_empty(tmp_path: Path) -> None:
    assert run(sessions_script(roots(tmp_path))).stdout == ""


async def test_reconcile_removes_orphans_only(tmp_path: Path) -> None:
    store = FakeStore()
    live = (await store.create_conversation()).id
    orphan, young, other = uuid.uuid4(), uuid.uuid4(), "wiki"
    paths = {
        name: make_session(tmp_path, name, old=name != young)
        for name in (live, orphan, young, other, ".tmp.9")
    }
    runner = ShellRunner(tmp_path)

    await worker(store, runner).reconcile_sessions(NOW)

    assert {name: path.exists() for name, path in paths.items()} == {
        live: True,
        orphan: False,
        young: True,
        other: True,
        ".tmp.9": True,
    }


async def test_a_run_removes_at_most_a_batch(tmp_path: Path) -> None:
    store = FakeStore()
    orphans = [uuid.uuid4() for _ in range(CLEANUP_BATCH + 5)]
    paths = [make_session(tmp_path, orphan) for orphan in orphans]
    cleaner = worker(store, ShellRunner(tmp_path))

    await cleaner.reconcile_sessions(NOW)
    assert sum(path.exists() for path in paths) == 5

    await cleaner.reconcile_sessions(NOW + timedelta(seconds=RECONCILE_SECONDS))
    assert not any(path.exists() for path in paths)


async def test_the_sweep_reconciles_at_most_once_an_hour() -> None:
    runner = StubRunner()
    cleaner = worker(FakeStore(), runner)

    await cleaner.sweep(NOW)
    await cleaner.sweep(NOW + timedelta(seconds=RECONCILE_SECONDS - 1))
    assert runner.calls == 1

    await cleaner.sweep(NOW + timedelta(seconds=RECONCILE_SECONDS))
    assert runner.calls == 2


async def test_a_failed_cleanup_does_not_fail_the_sweep(caplog: pytest.LogCaptureFixture) -> None:
    runner = StubRunner(exit_code=1, output="no disk")
    cleaner = worker(FakeStore(), runner)

    await cleaner.sweep(NOW)
    await cleaner.sweep(NOW + timedelta(minutes=1))

    assert "workspace cleanup failed" in caplog.text
    assert runner.calls == 1


async def test_a_store_failure_does_not_fail_the_sweep() -> None:
    class BrokenStore(FakeStore):
        async def existing_conversations(self, ids: object) -> set[uuid.UUID]:
            raise RuntimeError("db down")

    runner = StubRunner(output=f"{uuid.uuid4()}\n")

    await worker(BrokenStore(), runner).sweep(NOW)

    assert runner.calls == 1


async def test_without_a_sandbox_the_sweep_does_nothing() -> None:
    await worker(FakeStore(), None).sweep(NOW)
