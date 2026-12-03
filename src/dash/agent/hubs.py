"""What a conversation has loaded into its workspace, and the work of loading and publishing it."""

import uuid
from collections.abc import Mapping, Sequence
from typing import Protocol

from dash.agent.sandbox import CommandResult
from dash.agent.workspace import (
    BUSY_EXIT,
    CONFLICT_EXIT,
    DEFAULT_PROFILE,
    Mode,
    Profile,
    publish_script,
)
from dash.catalog import HUBS_DIR, REPOS_DIR, RESERVED_HUBS, Catalog, Selection
from dash.db import WorkspaceMount
from dash.files import FilesError


class Runner(Protocol):
    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult: ...


class Selections(Protocol):
    """Where a conversation's loaded hubs and repositories are kept."""

    async def workspace_mounts(self, conversation_id: uuid.UUID) -> Sequence[WorkspaceMount]: ...

    async def add_workspace_mount(
        self, conversation_id: uuid.UUID, kind: str, name: str, mode: str
    ) -> None: ...


class HubSync(Protocol):
    """Refresh a read-only hub before mounting it."""

    async def refresh_hub(self, hub: str) -> None: ...


class Workspaces:
    """Resolves what a conversation has loaded and loads and publishes hubs for it."""

    def __init__(
        self,
        catalog: Catalog,
        store: Selections,
        sandbox: Runner,
        profiles: Mapping[str, Profile],
        hub_sync: HubSync | None = None,
    ) -> None:
        self.catalog = catalog
        self.store = store
        self.sandbox = sandbox
        self.profiles = profiles
        self.hub_sync = hub_sync

    async def selections(self, conversation_id: uuid.UUID) -> list[Selection]:
        """Return what the conversation has loaded."""
        rows = await self.store.workspace_mounts(conversation_id)
        return [Selection.model_validate(row, from_attributes=True) for row in rows]

    async def profile(self, name: str, conversation_id: uuid.UUID) -> Profile:
        """Return the named profile, with what a chat conversation has loaded added to it."""
        base = self.profiles.get(name, Profile())
        if name != DEFAULT_PROFILE or self.catalog.empty:
            return base
        loaded = self.catalog.mounts(await self.selections(conversation_id))
        return base.model_copy(update={"mounts": [*base.mounts, *loaded]})

    async def load(self, conversation_id: uuid.UUID, selection: Selection) -> CommandResult:
        """Record the selection and set the workspace up, so a bad mount fails now."""
        await self.store.add_workspace_mount(
            conversation_id, selection.kind, selection.name, selection.mode
        )
        paths = [mount.path for mount in self.catalog.mounts([selection])]
        profile = await self.profile(DEFAULT_PROFILE, conversation_id)
        return await self.sandbox.run(
            f"ls -d {' '.join(paths)}", session=str(conversation_id), profile=profile
        )

    async def mount_hub(self, conversation_id: uuid.UUID, name: str, *, writable: bool) -> str:
        """Load the hub and return where it is, or why it could not be."""
        if name in RESERVED_HUBS:
            return f"Hub {name!r} is built in and cannot be mounted with mount_hub."
        hub = self.catalog.hub(name)
        if hub is None:
            return f"No hub named {name!r}. Hubs: {', '.join(h.name for h in self.catalog.hubs)}."
        if hub.upstream is not None:
            if writable:
                return f"Hub {name!r} uses a read-only upstream."
            if self.hub_sync is None:
                return f"Could not load {name!r}: the files service is not configured."
            try:
                await self.hub_sync.refresh_hub(name)
            except FilesError as ex:
                return f"Could not load {name!r}: {ex}"
        mode: Mode = "rw" if writable else "ro"
        result = await self.load(conversation_id, Selection(kind="hub", mode=mode, name=name))
        if result.exit_code != 0:
            return f"Could not load {name!r}: {result.output.strip()}"
        brought = "".join(f", {REPOS_DIR}/{s.rpartition('/')[2]}" for s in hub.repos)
        return f"Loaded hub {name!r} at {HUBS_DIR}/{name} ({mode}){brought}."

    async def mount_repo(self, conversation_id: uuid.UUID, source: str) -> str:
        """Load the repository read-only and return where it is, or why it could not be."""
        repo = self.catalog.repo(source)
        if repo is None:
            return f"No repository {source!r}. Repositories: {', '.join(self.repo_sources())}."
        result = await self.load(conversation_id, Selection(kind="repo", name=source))
        if result.exit_code != 0:
            return f"Could not load {source!r}: {result.output.strip()}"
        return f"Loaded {source!r} at {REPOS_DIR}/{repo.name} (ro)."

    def repo_sources(self) -> list[str]:
        """Return the `owner/repo` of every catalog repository."""
        return [repo.source for repo in self.catalog.repos]

    async def publish_hub(self, conversation_id: uuid.UUID, name: str, summary: str) -> str:
        """Merge the hub's changes into its `main` and return what happened."""
        hub = self.catalog.hub(name)
        if hub is None:
            return f"No hub named {name!r}."
        if hub.upstream is not None:
            return f"Hub {name!r} uses a read-only upstream."
        loaded = [s for s in await self.selections(conversation_id) if s.kind == "hub"]
        if not any(s.name == name and s.mode == "rw" for s in loaded):
            return f"Hub {name!r} is not loaded writable. Call mount_hub with writable=true first."
        profile = await self.profile(DEFAULT_PROFILE, conversation_id)
        result = await self.sandbox.run(
            publish_script(name, summary), session=str(conversation_id), profile=profile
        )
        output = result.output.strip()
        if result.exit_code == 0:
            return output if output.startswith("Nothing") else f"Published:\n{output}"
        if result.exit_code == CONFLICT_EXIT:
            files = ", ".join(output.split())
            return (
                f"Not published: your changes conflict with the hub in {files}. Your commits are "
                f"still in {HUBS_DIR}/{name}. Merge the hub's version of those files by hand "
                "(git fetch origin main && git rebase origin/main), then publish again."
            )
        if result.exit_code == BUSY_EXIT:
            return "Not published: the hub kept changing under the push. Try again."
        return f"Not published: {output}"
