import subprocess
import uuid
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from dash.agent.hubs import Workspaces
from dash.agent.sandbox import CommandResult
from dash.agent.workspace import Profile
from dash.catalog import Catalog, Hub
from dash.db import Store, Workflow
from dash.origin import Origin
from dash.queue import WORKFLOW, Job
from dash.threads import Status, TaskStatus
from dash.worker import NO_SANDBOX
from dash.workflows import StepKind
from dash.workflows.models import Step
from dash.workflows.run import first_message, open_run, script_command, script_report
from tests.fakes import FakeStore, make_workflow
from tests.test_routine_worker import Rig, rig
from tests.test_workflows import Setup

IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@t"]


def shell(script: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run the given script in a local shell and return how it ended."""
    return subprocess.run(  # noqa: S603 — a script the test built
        ["sh", "-c", script],  # noqa: S607 — sh is on every PATH
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def git(repo: Path, *args: str) -> str:
    """Run git in the given repository and return what it printed."""
    result = subprocess.run(  # noqa: S603 — fixed arguments in a test
        ["git", "-C", str(repo), *IDENTITY, *args],  # noqa: S607 — git is on every PATH
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


COMMIT = "a1b2c3d"
CATALOG = Catalog(hubs=[Hub(name="ops"), Hub(name="notes")])
SCRIPT = {
    "kind": "script",
    "title": "Deliver",
    "hub": "ops",
    "path": "bin/send.py",
    "commit": COMMIT,
}


class Recorder:
    """A sandbox that answers each command with the next scripted result and keeps the commands."""

    def __init__(self, *results: CommandResult) -> None:
        self.results = list(results)
        self.ran: list[str] = []

    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult:
        self.ran.append(command)
        return self.results.pop(0) if self.results else CommandResult(exit_code=0, output="")


async def workflow(r: Rig, steps: list[dict[str, Any]]) -> Workflow:
    return await r.routines.workflows.add(
        make_workflow(name="Paper", instructions="Make it.", steps=steps)
    )


async def run(r: Rig, row: Workflow, sandbox: Recorder | None) -> Job:
    if sandbox is not None:
        r.worker.workspaces = Workspaces(CATALOG, r.store, sandbox, {})
    r.worker.catalog = CATALOG
    conversation_id = uuid.uuid4()
    await r.worker.open(row, conversation_id, Origin.WORKFLOW)
    job = Job("1-0", uuid.uuid4().hex, str(conversation_id), WORKFLOW, {"workflow_id": row.id})
    await r.worker.handle(job)
    return job


def steps(r: Rig) -> list[tuple[str, str]]:
    return [(t.title, t.status) for t in r.store.tasks.rows if t.fixed]


def test_a_step_without_a_kind_is_an_agent_step() -> None:
    assert Step.model_validate({"title": "Gather"}).kind == StepKind.AGENT


@pytest.mark.parametrize(
    "fields",
    [
        {"path": None},
        {"commit": "main"},
        {"commit": "A1B2C3D"},
        {"path": "../escape.py"},
        {"path": "bin/.hidden.py"},
        {"path": "bin/send.rb"},
        {"kind": "agent"},
    ],
)
def test_a_bad_script_step_is_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate({**SCRIPT, **fields})


def test_a_script_in_a_hub_the_catalog_lacks_is_refused() -> None:
    api = Setup()

    refused = api.client.post(
        "/api/workflows",
        json={"name": "Paper", "instructions": "Make it.", "steps": [{**SCRIPT, "hub": "secret"}]},
    )

    assert (refused.status_code, refused.json()["detail"]) == (422, "Not in the catalog: secret.")


async def test_a_run_loads_the_hub_its_script_lives_in() -> None:
    store = FakeStore()
    row = make_workflow(
        id=1, steps=[SCRIPT], mounts=[{"kind": "hub", "mode": "rw", "name": "notes"}]
    )

    conversation = await open_run(
        cast("Store", store),
        None,
        row,
        conversation_id=uuid.uuid4(),
        origin=Origin.WORKFLOW,
        message=first_message(row),
        models=set(),
        catalog=CATALOG,
    )

    mounts = await store.workspace_mounts(conversation.id)
    assert sorted((m.name, m.mode) for m in mounts) == [("notes", "rw"), ("ops", "ro")]


def test_a_first_script_step_is_not_in_the_first_message() -> None:
    assert first_message(make_workflow(instructions="Make it.", steps=[SCRIPT])) == "Make it."


def test_the_command_runs_the_file_at_its_commit(tmp_path: Path) -> None:
    hub = tmp_path / "hubs" / "ops"
    (hub / "bin").mkdir(parents=True)
    git(hub, "init", "-q", "-b", "main")
    (hub / "bin" / "send.py").write_text(
        "import pathlib\nprint(pathlib.Path('out.txt').read_text())\n"
    )
    git(hub, "add", ".")
    git(hub, "commit", "-qm", "send")
    commit = git(hub, "rev-parse", "HEAD")
    (hub / "bin" / "send.py").write_text("print('changed after it was pinned')\n")
    (tmp_path / "out.txt").write_text("the paper")
    pinned = Step.model_validate({**SCRIPT, "commit": commit})
    missing = Step.model_validate({**SCRIPT, "commit": "0000000"})

    ran = shell(script_command(pinned), cwd=tmp_path)
    absent = shell(script_command(missing), cwd=tmp_path)

    assert (ran.returncode, ran.stdout) == (0, "the paper\n")
    assert absent.returncode != 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["hubs", "out.txt"]


def test_the_report_names_the_file_and_keeps_the_end_of_the_output() -> None:
    step = Step.model_validate(SCRIPT)

    report = script_report(step, 0, "x" * 5000 + "sent")

    assert report.startswith(f"Ran `bin/send.py` from hub ops at {COMMIT}: exited 0.")
    assert report.endswith("sent\n```")
    assert len(report) < 4100


async def test_a_script_between_two_turns_runs_once_and_the_next_turn_sees_it() -> None:
    r = await rig(["Written."], ["Checked."])
    sandbox = Recorder(CommandResult(exit_code=0, output="sent 1 file\n"))
    row = await workflow(r, [{"title": "Write"}, SCRIPT, {"title": "Check"}])

    job = await run(r, row, sandbox)

    assert len(r.model.requests) == 2
    assert len(sandbox.ran) == 1
    assert f"{COMMIT}:bin/send.py" in sandbox.ran[0]
    assert "sent 1 file" in str(r.model.requests[-1])
    assert steps(r) == [
        ("Write", TaskStatus.DONE),
        ("Deliver", TaskStatus.DONE),
        ("Check", TaskStatus.DONE),
    ]
    [conversation] = r.store.convs.values()
    assert conversation.status == Status.RESOLVED
    events = await r.events(job.job_id)
    assert [e["kind"] for e in events].count("done") == 1


async def test_a_run_that_starts_with_a_script_sends_the_instructions_with_the_next_turn() -> None:
    r = await rig(["Checked."])
    row = await workflow(r, [SCRIPT, {"title": "Check"}])

    await run(r, row, Recorder())

    sent = str(r.model.requests[0])
    assert "Make it." in sent
    assert "Step 2 of 2: Check" in sent


async def test_a_script_that_fails_stops_the_walk() -> None:
    r = await rig(["never"])
    sandbox = Recorder(CommandResult(exit_code=128, output="fatal: invalid object name\n"))
    row = await workflow(r, [SCRIPT, {"title": "Check"}])

    job = await run(r, row, sandbox)

    assert r.model.requests == []
    assert steps(r) == [("Deliver", TaskStatus.IN_PROGRESS), ("Check", TaskStatus.PENDING)]
    [conversation] = r.store.convs.values()
    assert conversation.status == Status.OPEN
    [(title, body)] = r.messages()
    assert title == "Run failed: Paper"
    assert "exited 128" in body
    assert (await r.events(job.job_id))[-1]["kind"] == "error"


async def test_a_script_without_a_sandbox_fails_with_the_reason() -> None:
    r = await rig()
    row = await workflow(r, [SCRIPT])

    await run(r, row, None)

    assert r.messages() == [("Run failed: Paper", NO_SANDBOX)]
    assert steps(r) == [("Deliver", TaskStatus.IN_PROGRESS)]


def test_the_suffix_picks_the_interpreter() -> None:
    shell = Step.model_validate({**SCRIPT, "path": "bin/send.sh"})

    assert " python3 .dash-script-" in script_command(Step.model_validate(SCRIPT))
    assert " sh .dash-script-" in script_command(shell)
