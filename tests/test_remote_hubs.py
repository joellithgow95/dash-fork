import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from dash.agent.workspace import Profile, Roots, setup_script
from dash.catalog import Catalog, Hub, HubUpstream
from dash.files.api import create_router
from dash.files.client import FilesClient
from dash.files.mirrors import HubMirrors
from dash.files.service import GitReader, allowed_hubs, create_files_service_app


async def run(*args: str) -> str:
    process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE)
    stdout, _ = await process.communicate()
    assert process.returncode == 0
    return stdout.decode().strip()


async def git(repo: Path, *args: str) -> str:
    return await run("git", "-C", str(repo), *args)


@pytest.mark.asyncio
async def test_remote_hub_refresh_and_open_original(tmp_path, monkeypatch):
    upstream = HubUpstream.model_validate(
        {
            "git_url": "http://gitea.internal/joel/project.git",
            "web_url": "https://gitea.example/joel/project",
        }
    )
    hub = Hub(name="project", upstream=upstream)
    catalog = Catalog(hubs=[hub])
    remote = tmp_path / "source"
    remote.mkdir()
    await git(remote, "init", "-q", "-b", "main")
    await git(remote, "config", "user.name", "Fixture")
    await git(remote, "config", "user.email", "fixture@example.com")
    attachments = remote / "attachments"
    attachments.mkdir()
    path = "attachments/render with spaces.step"
    pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{'1' * 64}\nsize 25000000\n"
    (remote / path).write_text(pointer)
    (remote / "AGENTS.md").write_text("First version")
    await git(remote, "add", ".")
    await git(remote, "commit", "-qm", "First version")
    first = await git(remote, "rev-parse", "HEAD")

    mirrors = HubMirrors(tmp_path / "remote-hubs", {"project": upstream})
    real_git = mirrors._git

    async def fetch_from_fixture(*args, url):
        await real_git(*(str(remote) if arg == url else arg for arg in args), url=url)

    monkeypatch.setattr(mirrors, "_git", fetch_from_fixture)
    reader = GitReader(tmp_path / "local-hubs", allowed_hubs(catalog), mirrors=mirrors)
    sidecar = create_files_service_app(reader)
    files = FilesClient("http://files", transport=httpx.ASGITransport(app=sidecar))
    app = FastAPI()
    app.include_router(create_router(files=files, catalog=catalog))
    transport = httpx.ASGITransport(app=app)

    await files.refresh_hub("project")
    tree = await files.tree("project", path="attachments")
    assert [(entry.path, entry.lfs, entry.size) for entry in tree.entries] == [
        (path, True, 25_000_000)
    ]
    session = "8276d928-b7ae-492d-b32d-25fad4f2f09c"
    roots = Roots(
        hubs=str(tmp_path / "local-hubs"),
        sessions=str(tmp_path / "sessions"),
        remote_hubs=str(mirrors.root),
    )
    setup = setup_script(session, Profile(mounts=[hub.mount("rw")]), roots)
    await run("sh", "-c", setup)
    mounted = Path(roots.sessions) / session / "hubs" / "project" / "AGENTS.md"
    assert mounted.read_text() == "First version"

    async with httpx.AsyncClient(transport=transport, base_url="http://dash") as client:
        params = {"path": path}
        response = await client.get("/api/files/project/original", params=params)
        assert response.status_code == 307
        assert response.headers["location"] == (
            f"https://gitea.example/joel/project/media/commit/{first}/attachments/render%20with%20spaces.step"
        )
        raw = await client.get("/api/files/project/raw", params=params)
        assert raw.status_code == 415
        assert "Open original" in raw.json()["detail"]

        (remote / path).write_text(pointer.replace("1" * 64, "2" * 64))
        (remote / "AGENTS.md").write_text("Second version")
        await git(remote, "commit", "-qam", "Second version")
        second = await git(remote, "rev-parse", "HEAD")
        mirrors.checked.clear()
        latest = await client.get("/api/files/project/original", params=params)
        assert f"/{second}/" in latest.headers["location"]
        await run("sh", "-c", setup)
        assert mounted.read_text() == "Second version"

        await asyncio.to_thread(remote.rename, tmp_path / "offline")
        mirrors.checked.clear()
        prior = await client.get("/api/files/project/original", params={**params, "rev": first})
        assert f"/{first}/" in prior.headers["location"]
        cached = await client.get("/api/files/project/raw", params={"path": "AGENTS.md"})
        assert cached.text == "Second version"
        missing = await client.get("/api/files/project/original", params={"path": "missing"})
        assert missing.status_code == 404

    await files.close()
