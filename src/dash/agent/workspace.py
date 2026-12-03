"""Per-conversation sandbox workspaces: profiles of mounts and the script that sets one up."""

import posixpath
import re
import shlex
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, Field, TypeAdapter, model_validator

SESSIONS_ROOT = "/config/workspace/sessions"
SHARED_ROOT = "/config/shared"
MIRRORS_ROOT = "/config/mirrors"
HUBS_ROOT = "/config/hubs"
REMOTE_HUBS_ROOT = "/config/remote-hubs"
DEFAULT_PROFILE = "default"
SETUP_TIMEOUT_SECONDS = 120
MIRROR_FRESH_MINUTES = 10
REFRESH_LOCK_STALE_MINUTES = 5
HUB_BRANCH = "main"
PUBLISH_TRIES = 3
SUMMARY_CHARS = 300
IDENTITY_NAME = "dash"
IDENTITY_EMAIL = "dash@users.noreply.github.com"
CLEANUP_SESSION = "cleanup"
CLEANUP_GRACE_MINUTES = 24 * 60
CLEANUP_BATCH = 20
REMOVED_MARK = "removed"

CONFLICT_EXIT = 3
BUSY_EXIT = 4

NAME = re.compile(r"[A-Za-z0-9._-]+")
REF = re.compile(r"[A-Za-z0-9._/-]*")
SESSION_NAME = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DOTS = frozenset({"", ".", ".."})

Kind = Literal["git", "hub", "shared"]
Mode = Literal["ro", "rw"]


@dataclass(frozen=True)
class Roots:
    """Where the sandbox keeps hubs, repository mirrors, sessions and shared directories."""

    hubs: str = HUBS_ROOT
    mirrors: str = MIRRORS_ROOT
    sessions: str = SESSIONS_ROOT
    shared: str = SHARED_ROOT
    remote_hubs: str = REMOTE_HUBS_ROOT


DEFAULT_ROOTS = Roots()


def _segments_ok(value: str) -> bool:
    """Return True if every segment of the given relative path is a plain name."""
    return all(NAME.fullmatch(part) and part not in DOTS for part in value.split("/"))


class Mount(BaseModel):
    """One thing placed in a session workspace."""

    kind: Kind
    mode: Mode = "ro"
    path: str
    ref: str = ""
    refresh: bool = False
    remote_cache: str = ""
    source: str
    summary: str = Field(default="", max_length=SUMMARY_CHARS)

    @model_validator(mode="after")
    def check(self) -> Self:
        """Raise ValueError if the path, source or ref could leave the workspace or the repo."""
        if not _segments_ok(self.path):
            raise ValueError(f"mount path {self.path!r} must be a relative path of plain names")
        if self.remote_cache and (
            self.kind != "hub"
            or self.mode != "ro"
            or not NAME.fullmatch(self.remote_cache)
            or self.remote_cache in DOTS
        ):
            raise ValueError("Only read-only hub mounts can use a remote cache name")
        if self.kind == "git":
            owner_repo = self.source.split("/")
            if len(owner_repo) != 2 or not _segments_ok(self.source):
                raise ValueError(f"git source {self.source!r} must be owner/repo")
            if not REF.fullmatch(self.ref) or self.ref.startswith("-"):
                raise ValueError(f"git ref {self.ref!r} is not a plain ref")
        elif "/" in self.source or not _segments_ok(self.source):
            raise ValueError(f"{self.kind} source {self.source!r} must be one plain name")
        return self


class Profile(BaseModel):
    """What a kind of session gets: its mounts, and whether commands carry the GitHub token."""

    github: bool = True
    mounts: list[Mount] = []


_PROFILES = TypeAdapter(dict[str, Profile])


def parse_profiles(text: str) -> dict[str, Profile]:
    """Return the profiles written as the given JSON object, or none."""
    return _PROFILES.validate_json(text) if text.strip() else {}


def session_dir(session: str) -> str:
    """Return the workspace directory of the given session."""
    return f"{SESSIONS_ROOT}/{session}"


def _place(target: str, build: Callable[[str], str], *, freeze: bool, upgrade: bool = False) -> str:
    """Return the shell that builds a directory beside `target` and links `target` to it."""
    name = f".{posixpath.basename(target)}."
    built = f"{shlex.quote(posixpath.dirname(target) + '/' + name)}$$"
    quoted = shlex.quote(target)
    lock = f"chmod -R a-w {built} && " if freeze else ""
    drop = (
        f"if [ -e {quoted} ] && [ ! -w {quoted}/. ]; then "
        f'real=$(cd {quoted} && pwd -P); rm -f {quoted}; chmod -R u+w "$real"; rm -rf "$real"; fi; '
        if upgrade
        else ""
    )
    return (
        f"{drop}if [ ! -e {quoted} ]; then rm -rf {built}; {build(built)} && {lock}"
        f"{{ ln -sn {shlex.quote(name)}$$ {quoted} 2>/dev/null || "
        f"{{ chmod -R u+w {built}; rm -rf {built}; }}; }}; fi"
    )


def _place_refresh(target: str, bare: str, *, pin: bool = False) -> str:
    """Return shell that atomically swaps a frozen hub clone symlink when `bare` HEAD advances."""
    parent = posixpath.dirname(target)
    base = posixpath.basename(target)
    quoted_target = shlex.quote(target)
    quoted_parent = shlex.quote(parent)
    quoted_prefix = shlex.quote(f".{base}.")
    clone = f'git clone --quiet --local {bare} "$tmp"'
    if pin:
        clone = (
            f'git clone --quiet --local --no-checkout {bare} "$tmp" && '
            'GIT_LFS_SKIP_SMUDGE=1 git -C "$tmp" checkout --quiet --detach "$sha"'
        )
    return (
        f"sha=$(git --git-dir {bare} rev-parse --verify HEAD 2>/dev/null || true); "
        'if [ -n "$sha" ]; then '
        f'snap={quoted_prefix}"$sha"; '
        f'dest={quoted_parent}/"$snap"; '
        f'tmp="$dest.$$"; '
        'if [ ! -e "$dest" ]; then '
        'rm -rf "$tmp"; '
        f'{clone} && chmod -R a-w "$tmp" && '
        '{ mv "$tmp" "$dest" 2>/dev/null || { chmod -R u+w "$tmp"; rm -rf "$tmp"; }; }; '
        "fi; "
        f'ln -sfn "$snap" {quoted_target}; '
        "fi"
    )


def _mirror_path(source: str, roots: Roots) -> str:
    """Return where the mirror of the given `owner/repo` lives."""
    return f"{roots.mirrors}/{source}.git"


def _mirror_create(source: str, roots: Roots) -> str:
    """Return the shell that makes the bare mirror of the given repository once."""
    url = shlex.quote(f"https://github.com/{source}")
    return _place(
        _mirror_path(source, roots),
        lambda tmp: (
            f"git clone --quiet --bare {url} {tmp} && git -C {tmp} config gc.auto 0 && "
            f"git -C {tmp} config remote.origin.fetch '+refs/heads/*:refs/heads/*' && "
            f"git -C {tmp} config --add remote.origin.fetch '+refs/tags/*:refs/tags/*' && "
            f"touch {tmp}/dash-fetched"
        ),
        freeze=False,
    )


def _mirror_refresh(source: str, roots: Roots) -> str:
    """Return shell that fetches the mirror unless it was fetched recently or is locked."""
    path = shlex.quote(_mirror_path(source, roots))
    stamp, lock = f"{path}/dash-fetched", f"{path}/dash-refresh.lock"
    return (
        f'if [ -z "$(find {stamp} -mmin -{MIRROR_FRESH_MINUTES} 2>/dev/null)" ]; then '
        f"find {lock} -maxdepth 0 -mmin +{REFRESH_LOCK_STALE_MINUTES} -exec rmdir {{}} \\; "
        f"2>/dev/null; if mkdir {lock} 2>/dev/null; then "
        f"git -C {path} fetch --quiet --prune origin && touch {stamp}; rmdir {lock}; fi; fi; true"
    )


def _git_steps(mount: Mount, target: str, roots: Roots) -> list[str]:
    """Return the shell steps that mirror the repository and clone it once into `target`."""
    branch = f"--branch {shlex.quote(mount.ref)} " if mount.ref else ""
    mirror = shlex.quote(_mirror_path(mount.source, roots))
    url = shlex.quote(f"https://github.com/{mount.source}")
    return [
        f"mkdir -p {shlex.quote(posixpath.dirname(_mirror_path(mount.source, roots)))}",
        _mirror_create(mount.source, roots),
        _place(
            target,
            lambda tmp: (
                f"{{ {_mirror_refresh(mount.source, roots)}; }} && "
                f"git clone --quiet --local {branch}{mirror} {tmp} && "
                f"git -C {tmp} remote set-url origin {url}"
            ),
            freeze=mount.mode == "ro",
            upgrade=mount.mode == "rw",
        ),
    ]


def _append_only_config(bare: str) -> str:
    """Return shell configuring a bare hub to refuse non-fast-forward pushes and deletes."""
    return (
        f"git -C {bare} config receive.denyNonFastForwards true && "
        f"git -C {bare} config receive.denyDeletes true"
    )


def _hub_seed(mount: Mount, roots: Roots) -> str:
    """Return the shell that makes the hub's bare repository once, with one commit."""
    text = shlex.quote(f"# {mount.source}\n\n{mount.summary}\n")
    identity = f"-c user.name={IDENTITY_NAME} -c user.email={IDENTITY_EMAIL}"
    return _place(
        f"{roots.hubs}/{mount.source}.git",
        lambda tmp: (
            f'seed="$(mktemp -d)" && git init -q -b {HUB_BRANCH} "$seed" && '
            f'printf %s {text} > "$seed/AGENTS.md" && git -C "$seed" add AGENTS.md && '
            f'git -C "$seed" {identity} commit -qm "create the hub" && '
            f'git clone -q --bare "$seed" {tmp} && {_append_only_config(tmp)} && rm -rf "$seed"'
        ),
        freeze=False,
    )


def _hub_steps(mount: Mount, target: str, roots: Roots) -> list[str]:
    """Return the shell steps that create the hub if needed and clone it into `target`."""
    if mount.remote_cache:
        mirror = shlex.quote(posixpath.join(roots.remote_hubs, mount.remote_cache))
        return [f"test -d {mirror}", _place_refresh(target, mirror, pin=True)]
    bare = shlex.quote(f"{roots.hubs}/{mount.source}.git")
    writable = mount.mode == "rw"
    if not writable and mount.refresh:
        return [
            f"mkdir -p {shlex.quote(roots.hubs)}",
            _hub_seed(mount, roots),
            _place_refresh(target, bare),
        ]

    def clone(tmp: str) -> str:
        """Return the shell that clones the hub into `tmp`, with a commit identity if writable."""
        command = f"git clone --quiet --local {bare} {tmp}"
        if not writable:
            return command
        return (
            f"{command} && git -C {tmp} config user.name {IDENTITY_NAME} && "
            f"git -C {tmp} config user.email {IDENTITY_EMAIL}"
        )

    return [
        f"mkdir -p {shlex.quote(roots.hubs)}",
        _hub_seed(mount, roots),
        _place(target, clone, freeze=not writable, upgrade=writable),
    ]


def seed_wiki_hub_script(schema: str, roots: Roots = DEFAULT_ROOTS) -> str:
    """Return shell that idempotently creates the bare `wiki` hub (moving any legacy wiki)."""
    hubs_dir = shlex.quote(roots.hubs)
    bare = f"{roots.hubs}/wiki.git"
    quoted_bare = shlex.quote(bare)
    legacy = shlex.quote(f"{roots.shared}/wiki")
    moved = shlex.quote(f"{roots.shared}/wiki.moved")
    quoted_schema = shlex.quote(schema)
    identity = f"-c user.name={IDENTITY_NAME} -c user.email={IDENTITY_EMAIL}"
    build_fresh = (
        f'seed="$(mktemp -d)" && git init -q -b {HUB_BRANCH} "$seed" && '
        f'printf %s {quoted_schema} > "$seed/WIKI.md" && '
        f"printf '# Index\\n' > \"$seed/_index.md\" && "
        f'git -C "$seed" add WIKI.md _index.md && '
        f'git -C "$seed" {identity} commit -qm "seed the wiki" && '
        f'git clone -q --bare "$seed" {{tmp}} && {_append_only_config("{tmp}")} && rm -rf "$seed"'
    )
    place_legacy = _place(
        bare,
        lambda tmp: f"git clone -q --bare {legacy} {tmp} && {_append_only_config(tmp)}",
        freeze=False,
    )
    place_fresh = _place(
        bare,
        lambda tmp: build_fresh.replace("{tmp}", tmp),
        freeze=False,
    )
    return (
        f"set -e; mkdir -p {hubs_dir}; "
        f"if [ ! -e {quoted_bare} ]; then "
        f"if [ -d {legacy}/.git ]; then "
        f"{place_legacy}; "
        f"[ ! -e {moved} ] && mv {legacy} {moved} 2>/dev/null || true; "
        f"else {place_fresh}; fi; "
        f"fi; "
        f"{_append_only_config(quoted_bare)}"
    )


def seed_artifacts_hub_script(roots: Roots = DEFAULT_ROOTS) -> str:
    """Return the shell that idempotently creates the bare `artifacts` hub."""
    mount = Mount(
        kind="hub",
        mode="ro",
        path="hubs/artifacts",
        source="artifacts",
        summary="Durable versioned artifacts created by dash.",
    )
    quoted_bare = shlex.quote(f"{roots.hubs}/artifacts.git")
    return (
        f"set -e; mkdir -p {shlex.quote(roots.hubs)}; "
        f"{_hub_seed(mount, roots)}; "
        f"{_append_only_config(quoted_bare)}"
    )


def _shared_mount(mount: Mount, target: str, shared_root: str) -> str:
    """Return the shell that links, or once copies, the given shared mount."""
    source = shlex.quote(f"{shared_root}/{mount.source}")
    if mount.mode == "rw":
        quoted = shlex.quote(target)
        return f"[ -L {quoted} ] || ln -sn {source} {quoted} 2>/dev/null || [ -L {quoted} ]"
    return _place(target, lambda tmp: f"cp -a {source} {tmp}", freeze=True)


def _mount_steps(mount: Mount, root: str, roots: Roots) -> list[str]:
    """Return the shell steps that bring the given mount up to date in the workspace at `root`."""
    target = f"{root}/{mount.path}"
    parent = f"mkdir -p {shlex.quote(posixpath.dirname(target))}"
    if mount.kind == "git":
        return [parent, *_git_steps(mount, target, roots)]
    if mount.kind == "hub":
        return [parent, *_hub_steps(mount, target, roots)]
    source = f"mkdir -p {shlex.quote(f'{roots.shared}/{mount.source}')}"
    return [parent, source, _shared_mount(mount, target, roots.shared)]


def setup_script(
    session: str,
    profile: Profile,
    roots: Roots = DEFAULT_ROOTS,
    *,
    sessions_root: str | None = None,
    shared_root: str | None = None,
) -> str:
    """Return the shell that creates the session's workspace and brings its mounts up to date."""
    effective = Roots(
        hubs=roots.hubs,
        mirrors=roots.mirrors,
        sessions=sessions_root or roots.sessions,
        shared=shared_root or roots.shared,
        remote_hubs=roots.remote_hubs,
    )
    root = f"{effective.sessions}/{session}"
    steps = [
        f"mkdir -p {shlex.quote(root)}",
        *(step for mount in profile.mounts for step in _mount_steps(mount, root, effective)),
    ]
    return "set -e; " + "; ".join(steps)


def _aged(directory: str) -> str:
    """Return the shell test that is true if the directory was last changed past the grace."""
    return f'[ -n "$(find {directory} -maxdepth 0 -mmin +{CLEANUP_GRACE_MINUTES})" ]'


def sessions_script(roots: Roots = DEFAULT_ROOTS) -> str:
    """Return the shell that prints the name of each session directory past the grace period."""
    each = '"$d"'
    return (
        f"cd {shlex.quote(roots.sessions)} 2>/dev/null || exit 0; "
        f"for d in *; do [ -d {each} ] && [ ! -L {each} ] && {_aged(each)} "
        f"&& echo {each}; done; true"
    )


def session_ids(output: str) -> list[uuid.UUID]:
    """Return the session ids among the lines of the given listing, skipping other names."""
    return [uuid.UUID(line) for line in output.split() if SESSION_NAME.fullmatch(line)]


def _remove_step(path: str, session: uuid.UUID) -> str:
    """Return the shell that deletes the aged session directory at `path` and says so."""
    directory = shlex.quote(path)
    return (
        f"if [ -d {directory} ] && [ ! -L {directory} ] && {_aged(directory)}; then "
        f"find {directory} -type d -exec chmod u+w {{}} + && rm -rf {directory} && "
        f"echo {REMOVED_MARK} {session}; fi"
    )


def remove_sessions_script(ids: list[uuid.UUID], roots: Roots = DEFAULT_ROOTS) -> str:
    """Return the shell that deletes the given sessions' directories and prints each one it did."""
    steps = [_remove_step(f"{roots.sessions}/{session}", session) for session in ids]
    return "; ".join([*steps, "true"])


def publish_script(name: str, message: str, *, path: str | None = None) -> str:
    """Return the shell that commits a hub clone, rebases it onto `main` and pushes."""
    clone_dir = path or f"hubs/{name}"
    return "\n".join(
        [
            f"cd {shlex.quote(clone_dir)} || exit 1",
            "git add -A",
            f"git diff --cached --quiet || git commit -q -m {shlex.quote(message)}",
            f"for try in {' '.join(str(n) for n in range(1, PUBLISH_TRIES + 1))}; do",
            f"  git fetch -q origin {HUB_BRANCH} || exit 1",
            f"  git rebase -q origin/{HUB_BRANCH} >/dev/null 2>&1 || {{",
            "    git diff --name-only --diff-filter=U; git rebase --abort; "
            f"exit {CONFLICT_EXIT}; }}",
            f"  log=$(git log --format='%h %s' origin/{HUB_BRANCH}..HEAD)",
            '  [ -n "$log" ] || { echo "Nothing to publish."; exit 0; }',
            f'  git push -q origin HEAD:{HUB_BRANCH} 2>/dev/null && {{ echo "$log"; exit 0; }}',
            "done",
            f"exit {BUSY_EXIT}",
        ]
    )
