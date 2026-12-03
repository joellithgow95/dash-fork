"""The catalog of hubs and repositories a conversation can load, and what loading one means."""

from collections.abc import Iterable
from hashlib import sha256
from typing import Literal, Self

from pydantic import AnyHttpUrl, BaseModel, Field, model_validator

from dash.agent.workspace import SUMMARY_CHARS, Mode, Mount

HUBS_DIR = "hubs"
REPOS_DIR = "repos"
RESERVED_HUBS = frozenset({"artifacts", "wiki"})

SelectionKind = Literal["hub", "repo"]

CATALOG_HINT = (
    "You can load project material into your workspace. Hubs are git repositories of notes: "
    "`mount_hub` puts one at `hubs/<name>`, read-only unless you pass `writable`. Read its "
    "`AGENTS.md` first. Commit changes in a writable hub and call `publish_hub` to merge them "
    "back, which asks the person to approve. Repositories are code: `mount_repo` puts one at "
    "`repos/<name>`, read-only. Load only what the task needs."
)


class HubUpstream(BaseModel):
    """Operator-configured Git and browser endpoints for a Gitea repository."""

    git_url: AnyHttpUrl
    web_url: AnyHttpUrl

    @model_validator(mode="after")
    def check(self) -> Self:
        """Keep credentials and ambiguous paths out of repository URLs."""
        for url in (self.git_url, self.web_url):
            if url.username or url.password or url.query is not None or url.fragment is not None:
                raise ValueError(
                    "Hub upstream URLs cannot contain credentials, a query or a fragment"
                )
        git_path = (self.git_url.path or "").rstrip("/")
        web_path = (self.web_url.path or "").rstrip("/")
        if not git_path.endswith(".git") or git_path.removesuffix(".git") != web_path:
            raise ValueError("Hub upstream URLs must point to the same Gitea repository")
        if len(web_path.strip("/").split("/")) < 2:
            raise ValueError("Hub upstream URLs must identify a repository owner and name")
        return self

    def cache_name(self, hub: str) -> str:
        """Name a mirror without sharing it with another configured upstream."""
        return f"{hub}-{sha256(str(self.git_url).encode()).hexdigest()[:16]}.git"


class Hub(BaseModel):
    """A hub a conversation can load, and the repositories that go with it."""

    name: str
    repos: list[str] = []
    summary: str = Field(default="", max_length=SUMMARY_CHARS)
    upstream: HubUpstream | None = None

    def mount(self, mode: Mode) -> Mount:
        """Return the mount that puts this hub in a workspace."""
        return Mount(
            kind="hub",
            mode="ro" if self.upstream is not None else mode,
            path=f"{HUBS_DIR}/{self.name}",
            source=self.name,
            summary=self.summary,
            remote_cache=self.upstream.cache_name(self.name) if self.upstream else "",
        )


class Repo(BaseModel):
    """A GitHub repository a conversation can load."""

    ref: str = ""
    source: str
    summary: str = Field(default="", max_length=SUMMARY_CHARS)

    @property
    def name(self) -> str:
        """Return the repository's name without its owner."""
        return self.source.rpartition("/")[2]

    def mount(self, mode: Mode) -> Mount:
        """Return the mount that puts this repository in a workspace."""
        return Mount(
            kind="git", mode=mode, path=f"{REPOS_DIR}/{self.name}", ref=self.ref, source=self.source
        )


class Selection(BaseModel):
    """A hub or repository a conversation has loaded. A repository's name is `owner/repo`."""

    kind: SelectionKind
    mode: Mode = "ro"
    name: str


class Catalog(BaseModel):
    """Every hub and repository a conversation can load."""

    hubs: list[Hub] = []
    repos: list[Repo] = []

    @model_validator(mode="after")
    def check(self) -> Self:
        """Raise ValueError if an entry is unmountable, reserved, duplicated or lists a stranger."""
        for hub in self.hubs:
            if hub.name in RESERVED_HUBS:
                raise ValueError(f"hub name {hub.name!r} is reserved for a built-in hub")
            hub.mount("ro")
        for repo in self.repos:
            repo.mount("ro")
        hub_names = [hub.name for hub in self.hubs]
        repo_names = [repo.name for repo in self.repos]
        sources = {repo.source for repo in self.repos}
        if len(set(hub_names)) != len(hub_names):
            raise ValueError("hub names must be unique")
        if len(set(repo_names)) != len(repo_names):
            raise ValueError("repository names must be unique")
        missing = sorted({s for hub in self.hubs for s in hub.repos if s not in sources})
        if missing:
            raise ValueError(f"hubs list repositories that are not in repos: {', '.join(missing)}")
        return self

    @classmethod
    def parse(cls, text: str) -> Self:
        """Return the catalog written as the given JSON object, or the empty catalog."""
        return cls.model_validate_json(text) if text.strip() else cls()

    @property
    def empty(self) -> bool:
        """Return True if there is nothing to load."""
        return not self.hubs and not self.repos

    def hub(self, name: str) -> Hub | None:
        """Return the hub with the given name, if there is one."""
        return next((hub for hub in self.hubs if hub.name == name), None)

    def repo(self, source: str) -> Repo | None:
        """Return the repository with the given `owner/repo`, if there is one."""
        return next((repo for repo in self.repos if repo.source == source), None)

    def holds(self, selection: Selection) -> bool:
        """Return True if the catalog has the hub or repository the selection names."""
        found = self.hub(selection.name) if selection.kind == "hub" else self.repo(selection.name)
        return found is not None

    def mounts(self, selections: Iterable[Selection]) -> list[Mount]:
        """Return the mounts for the given selections, leaving out what the catalog lacks."""
        chosen = list(selections)
        hubs: list[tuple[Hub, Mode]] = [
            (hub, s.mode)
            for s in chosen
            if s.kind == "hub"
            for hub in self.hubs
            if hub.name == s.name
        ]
        repos: list[tuple[Repo, Mode]] = [
            (repo, s.mode)
            for s in chosen
            if s.kind == "repo"
            for repo in self.repos
            if repo.source == s.name
        ]
        by_source = {repo.source: repo for repo in self.repos}
        mounts = [
            *(by_source[source].mount("ro") for hub, _ in hubs for source in hub.repos),
            *(hub.mount(mode) for hub, mode in hubs),
            *(repo.mount(mode) for repo, mode in repos),
        ]
        return list({mount.path: mount for mount in mounts}.values())

    def index(self) -> str:
        """Return what chat is told about the catalog, or an empty string if it is empty."""
        if self.empty:
            return ""
        hubs = [
            f"- {hub.name}"
            + (f" — {hub.summary}" if hub.summary else "")
            + (f" (brings {', '.join(hub.repos)})" if hub.repos else "")
            for hub in self.hubs
        ]
        repos = [
            f"- {repo.source}" + (f" — {repo.summary}" if repo.summary else "")
            for repo in self.repos
        ]
        sections = [
            CATALOG_HINT,
            "Hubs:\n" + "\n".join(hubs) if hubs else "",
            "Repositories:\n" + "\n".join(repos) if repos else "",
        ]
        return "\n\n".join(section for section in sections if section)
