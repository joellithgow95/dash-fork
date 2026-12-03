"""Refresh read-only Gitea hub mirrors for Files and the agent workspace."""

import asyncio
import base64
import logging
import os
import tempfile
import time
from pathlib import Path

from dash.catalog import HubUpstream
from dash.files import FilesUnavailableError

REFRESH_SECONDS = 30
GIT_TIMEOUT = 20
logger = logging.getLogger(__name__)


class HubMirrors:
    """Keep one last-known-good mirror per configured repository."""

    def __init__(
        self,
        root: Path,
        upstreams: dict[str, HubUpstream],
        username: str = "",
        token: str = "",
    ) -> None:
        if bool(username) != bool(token):
            raise ValueError("Gitea read credentials require both a username and a token")
        self.root = root
        self.upstreams = upstreams
        self.authorization = (
            base64.b64encode(f"{username}:{token}".encode()).decode() if token else ""
        )
        self.checked: dict[str, float] = {}
        self.locks = {name: asyncio.Lock() for name in upstreams}

    async def _git(self, *args: str, url: str) -> None:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "0"}
        if self.authorization:
            env.update(
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0=f"http.{url}.extraHeader",
                GIT_CONFIG_VALUE_0=f"Authorization: Basic {self.authorization}",
            )
        process = await asyncio.create_subprocess_exec(
            "git",
            "-c",
            "http.followRedirects=false",
            *args,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            code = await asyncio.wait_for(process.wait(), GIT_TIMEOUT)
        except (TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
        if code:
            raise FilesUnavailableError("Gitea hub fetch failed")

    async def refresh(self, hub: str) -> Path:
        """Fetch main atomically, serving the existing mirror during an outage."""
        upstream = self.upstreams[hub]
        bare = self.root / upstream.cache_name(hub)
        async with self.locks[hub]:
            if time.monotonic() - self.checked.get(hub, float("-inf")) < REFRESH_SECONDS:
                if bare.is_dir():
                    return bare
                raise FilesUnavailableError(f"Gitea hub {hub!r} is unavailable.")
            url = str(upstream.git_url)
            try:
                if bare.is_dir():
                    await self._fetch(bare, url)
                else:
                    self.root.mkdir(parents=True, exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=self.root) as staging:
                        await self._git("init", "--bare", "--initial-branch=main", staging, url=url)
                        await self._fetch(Path(staging), url)
                        await asyncio.to_thread(Path(staging).rename, bare)
            except (OSError, TimeoutError, FilesUnavailableError):
                if not bare.is_dir():
                    raise FilesUnavailableError(f"Gitea hub {hub!r} is unavailable.") from None
                logger.warning("Using the cached copy of Gitea hub %s after a failed refresh", hub)
            finally:
                self.checked[hub] = time.monotonic()
            return bare

    async def _fetch(self, bare: Path, url: str) -> None:
        await self._git(
            "-C",
            str(bare),
            "fetch",
            "--atomic",
            "--no-tags",
            "--",
            url,
            "refs/heads/main:refs/heads/main",
            url=url,
        )
