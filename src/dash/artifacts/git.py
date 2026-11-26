"""Git writes to the built-in `artifacts` hub, executed inside the sandbox."""

import shlex
import uuid
from dataclasses import dataclass

from dash.agent.sandbox import SandboxIO, SandboxReadError, normalize_workspace_path
from dash.agent.workspace import (
    DEFAULT_ROOTS,
    HUB_BRANCH,
    IDENTITY_EMAIL,
    IDENTITY_NAME,
    PUBLISH_TRIES,
    Profile,
    Roots,
    seed_artifacts_hub_script,
)
from dash.files import DEFAULT_FILES_MAX_BYTES, validate_path, validate_rev

ARTIFACT_SESSION = "artifacts"

COMMIT_FILE_SCRIPT = """
import os, shutil, subprocess, sys, tempfile

bare, src_rel, dest_rel, max_bytes_s, message, branch, name, email, tries_s = sys.argv[1:10]
max_bytes = int(max_bytes_s)
tries = int(tries_s)

base = os.path.realpath('.')
src = os.path.realpath(os.path.join(base, src_rel))
if os.path.commonpath([base, src]) != base:
    sys.exit('Path escapes workspace.')
if not os.path.isfile(src):
    sys.exit('File not found.')
size = os.path.getsize(src)
if size > max_bytes:
    sys.exit(f'File is too large ({size} bytes; limit {max_bytes}).')

def git(cwd, *args, check=True):
    res = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        sys.exit(res.stderr.strip() or res.stdout.strip() or f'git failed ({res.returncode})')
    return res

tmp = tempfile.mkdtemp(prefix='dash-artifact-')
try:
    res = subprocess.run(
        ['git', 'clone', '--quiet', '--no-hardlinks', bare, tmp], capture_output=True, text=True
    )
    if res.returncode != 0:
        sys.exit(res.stderr.strip() or 'Failed to clone artifacts hub.')
    git(tmp, 'config', 'user.name', name)
    git(tmp, 'config', 'user.email', email)
    target = os.path.join(tmp, dest_rel)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(src, target)
    git(tmp, 'add', '--', dest_rel)
    diff = git(tmp, 'diff', '--cached', '--quiet', check=False)
    if diff.returncode == 0:
        rev = git(tmp, 'rev-parse', 'HEAD').stdout.strip()
        count = git(tmp, 'rev-list', '--count', branch, '--', dest_rel).stdout.strip()
        print('noop')
        print(rev)
        print(count)
        sys.exit(0)
    git(tmp, 'commit', '-q', '-m', message)
    for _ in range(tries):
        git(tmp, 'fetch', '-q', 'origin', branch)
        rb = git(tmp, 'rebase', '-q', f'origin/{branch}', check=False)
        if rb.returncode != 0:
            git(tmp, 'rebase', '--abort', check=False)
            sys.exit('Conflict while publishing artifact.')
        push = git(tmp, 'push', '-q', 'origin', f'HEAD:{branch}', check=False)
        if push.returncode == 0:
            rev = git(tmp, 'rev-parse', 'HEAD').stdout.strip()
            count = git(tmp, 'rev-list', '--count', 'HEAD', '--', dest_rel).stdout.strip()
            print('committed')
            print(rev)
            print(count)
            sys.exit(0)
    sys.exit('Artifact hub kept changing under push.')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
""".strip()

ROLLBACK_SCRIPT = """
import os, shutil, subprocess, sys, tempfile

bare, dest_rel, target_rev, message, branch, name, email, tries_s = sys.argv[1:9]
tries = int(tries_s)

def git(cwd, *args, check=True, text=True):
    res = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=text)
    if check and res.returncode != 0:
        err = res.stderr if text else res.stderr.decode(errors='replace')
        sys.exit(err.strip() or f'git failed ({res.returncode})')
    return res

tmp = tempfile.mkdtemp(prefix='dash-artifact-rb-')
try:
    res = subprocess.run(
        ['git', 'clone', '--quiet', '--no-hardlinks', bare, tmp], capture_output=True, text=True
    )
    if res.returncode != 0:
        sys.exit(res.stderr.strip() or 'Failed to clone artifacts hub.')
    git(tmp, 'config', 'user.name', name)
    git(tmp, 'config', 'user.email', email)
    blob = git(tmp, 'show', f'{target_rev}:{dest_rel}', text=False).stdout
    target = os.path.join(tmp, dest_rel)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, 'wb') as f:
        f.write(blob)
    git(tmp, 'add', '--', dest_rel)
    diff = git(tmp, 'diff', '--cached', '--quiet', check=False)
    if diff.returncode == 0:
        rev = git(tmp, 'rev-parse', 'HEAD').stdout.strip()
        count = git(tmp, 'rev-list', '--count', branch, '--', dest_rel).stdout.strip()
        print('noop')
        print(rev)
        print(count)
        sys.exit(0)
    git(tmp, 'commit', '-q', '-m', message)
    for _ in range(tries):
        git(tmp, 'fetch', '-q', 'origin', branch)
        rb = git(tmp, 'rebase', '-q', f'origin/{branch}', check=False)
        if rb.returncode != 0:
            git(tmp, 'rebase', '--abort', check=False)
            sys.exit('Conflict while rolling back artifact.')
        push = git(tmp, 'push', '-q', 'origin', f'HEAD:{branch}', check=False)
        if push.returncode == 0:
            rev = git(tmp, 'rev-parse', 'HEAD').stdout.strip()
            count = git(tmp, 'rev-list', '--count', 'HEAD', '--', dest_rel).stdout.strip()
            print('committed')
            print(rev)
            print(count)
            sys.exit(0)
    sys.exit('Artifact hub kept changing under push.')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
""".strip()

REMOVE_SCRIPT = """
import os, shutil, subprocess, sys, tempfile

bare, dest_rel, message, branch, name, email, tries_s = sys.argv[1:8]
tries = int(tries_s)

def git(cwd, *args, check=True):
    res = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        sys.exit(res.stderr.strip() or res.stdout.strip() or f'git failed ({res.returncode})')
    return res

tmp = tempfile.mkdtemp(prefix='dash-artifact-rm-')
try:
    res = subprocess.run(
        ['git', 'clone', '--quiet', '--no-hardlinks', bare, tmp], capture_output=True, text=True
    )
    if res.returncode != 0:
        sys.exit(res.stderr.strip() or 'Failed to clone artifacts hub.')
    git(tmp, 'config', 'user.name', name)
    git(tmp, 'config', 'user.email', email)
    rm = git(tmp, 'rm', '-q', '--ignore-unmatch', '--', dest_rel)
    diff = git(tmp, 'diff', '--cached', '--quiet', check=False)
    if diff.returncode == 0:
        sys.exit(0)
    git(tmp, 'commit', '-q', '-m', message)
    for _ in range(tries):
        git(tmp, 'fetch', '-q', 'origin', branch)
        rb = git(tmp, 'rebase', '-q', f'origin/{branch}', check=False)
        if rb.returncode != 0:
            git(tmp, 'rebase', '--abort', check=False)
            sys.exit('Conflict while deleting artifact.')
        push = git(tmp, 'push', '-q', 'origin', f'HEAD:{branch}', check=False)
        if push.returncode == 0:
            sys.exit(0)
    sys.exit('Artifact hub kept changing under push.')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
""".strip()


class ArtifactGitError(RuntimeError):
    """Raised when committing or pushing to the `artifacts` hub fails."""


@dataclass(frozen=True)
class WriteResult:
    """Outcome of writing a version to the `artifacts` hub."""

    changed: bool
    rev: str
    version: int


def commit_message(
    summary: str,
    *,
    default: str,
    conversation_id: uuid.UUID | None = None,
    message_id: int | None = None,
) -> str:
    """Format a commit message with optional Dash conversation and message trailers."""
    headline = summary.strip() or default
    trailers = [
        *([f"Dash-Conversation: {conversation_id}"] if conversation_id is not None else []),
        *([f"Dash-Message: {message_id}"] if message_id is not None else []),
    ]
    return f"{headline}\n\n" + "\n".join(trailers) if trailers else headline


def _parse_write_output(stdout: bytes) -> WriteResult:
    lines = [line.strip() for line in stdout.decode("utf-8", errors="replace").splitlines() if line]
    if len(lines) < 3 or lines[0] not in ("committed", "noop") or not lines[2].isdigit():
        raise ArtifactGitError(f"Unexpected artifact commit output: {lines!r}")
    return WriteResult(changed=lines[0] == "committed", rev=lines[1], version=int(lines[2]))


class ArtifactWriter:
    """Writes, rolls back and deletes artifact files in `/config/hubs/artifacts.git`."""

    def __init__(
        self,
        sandbox: SandboxIO,
        *,
        max_bytes: int = DEFAULT_FILES_MAX_BYTES,
        roots: Roots = DEFAULT_ROOTS,
    ) -> None:
        self.sandbox = sandbox
        self.max_bytes = max_bytes
        self.roots = roots

    @property
    def bare(self) -> str:
        """Return the path to the bare `artifacts` hub inside the sandbox."""
        return f"{self.roots.hubs}/artifacts.git"

    async def ensure_hub(self) -> None:
        """Idempotently create the bare `artifacts` hub with append-only git settings."""
        result = await self.sandbox.run(
            seed_artifacts_hub_script(self.roots),
            session=ARTIFACT_SESSION,
            profile=Profile(github=False),
        )
        if result.exit_code != 0:
            raise ArtifactGitError(result.output.strip() or "Failed to seed artifacts hub.")

    async def write_from_workspace(
        self,
        *,
        session: str,
        profile: Profile,
        workspace_path: str,
        dest_path: str,
        summary: str,
        conversation_id: uuid.UUID | None = None,
        message_id: int | None = None,
    ) -> WriteResult:
        """Copy a workspace file directly into `artifacts.git` inside the sandbox and push."""
        try:
            rel_src = normalize_workspace_path(workspace_path)
        except SandboxReadError as ex:
            raise ArtifactGitError(str(ex)) from ex
        rel_dest = validate_path(dest_path)
        msg = commit_message(
            summary,
            default=f"Publish {rel_dest}",
            conversation_id=conversation_id,
            message_id=message_id,
        )
        args = [
            "python3",
            "-c",
            COMMIT_FILE_SCRIPT,
            self.bare,
            rel_src,
            rel_dest,
            str(self.max_bytes),
            msg,
            HUB_BRANCH,
            IDENTITY_NAME,
            IDENTITY_EMAIL,
            str(PUBLISH_TRIES),
        ]
        code, stdout, stderr = await self.sandbox.run_raw(
            " ".join(shlex.quote(arg) for arg in args),
            session=session,
            profile=profile,
        )
        if code != 0:
            reason = (
                stderr.decode(errors="replace").strip() or stdout.decode(errors="replace").strip()
            )
            raise ArtifactGitError(reason or "Failed to publish workspace file.")
        return _parse_write_output(stdout)

    async def write_inline(
        self,
        *,
        dest_path: str,
        data: bytes,
        summary: str,
        conversation_id: uuid.UUID | None = None,
        message_id: int | None = None,
    ) -> WriteResult:
        """Stream inline bytes into the sandbox and commit them to `artifacts.git`."""
        rel_dest = validate_path(dest_path)
        if len(data) > self.max_bytes:
            raise ArtifactGitError(
                f"File is too large ({len(data)} bytes; limit {self.max_bytes})."
            )
        staging = f".staging/{uuid.uuid4().hex}"
        profile = Profile(github=False)
        await self.sandbox.write_file(
            staging, data, session=ARTIFACT_SESSION, profile=profile, max_bytes=self.max_bytes
        )
        try:
            return await self.write_from_workspace(
                session=ARTIFACT_SESSION,
                profile=profile,
                workspace_path=staging,
                dest_path=rel_dest,
                summary=summary,
                conversation_id=conversation_id,
                message_id=message_id,
            )
        finally:
            await self.sandbox.run(
                f"rm -f {shlex.quote(staging)}", session=ARTIFACT_SESSION, profile=profile
            )

    async def read_head(self, dest_path: str) -> bytes:
        """Read the current `main` bytes of `dest_path` directly from `artifacts.git`."""
        rel_dest = validate_path(dest_path)
        cmd = (
            f"git -c safe.directory=* --git-dir {shlex.quote(self.bare)} "
            f"show {shlex.quote(f'{HUB_BRANCH}:{rel_dest}')}"
        )
        code, stdout, stderr = await self.sandbox.run_raw(
            cmd, session=ARTIFACT_SESSION, profile=Profile(github=False)
        )
        if code != 0:
            raise ArtifactGitError(
                stderr.decode(errors="replace").strip() or f"Missing {rel_dest} in artifacts hub."
            )
        return stdout

    async def rollback(
        self,
        *,
        dest_path: str,
        target_rev: str,
        target_version: int,
        conversation_id: uuid.UUID | None = None,
    ) -> WriteResult:
        """Append a new commit restoring `dest_path` from `target_rev`."""
        rel_dest = validate_path(dest_path)
        clean_rev = validate_rev(target_rev)
        msg = commit_message(
            f"Restored from v{target_version}",
            default=f"Restored from v{target_version}",
            conversation_id=conversation_id,
        )
        args = [
            "python3",
            "-c",
            ROLLBACK_SCRIPT,
            self.bare,
            rel_dest,
            clean_rev,
            msg,
            HUB_BRANCH,
            IDENTITY_NAME,
            IDENTITY_EMAIL,
            str(PUBLISH_TRIES),
        ]
        code, stdout, stderr = await self.sandbox.run_raw(
            " ".join(shlex.quote(arg) for arg in args),
            session=ARTIFACT_SESSION,
            profile=Profile(github=False),
        )
        if code != 0:
            reason = (
                stderr.decode(errors="replace").strip() or stdout.decode(errors="replace").strip()
            )
            raise ArtifactGitError(reason or "Failed to roll back artifact.")
        return _parse_write_output(stdout)

    async def remove(
        self,
        *,
        dest_path: str,
        artifact_id: str,
        conversation_id: uuid.UUID | None = None,
    ) -> None:
        """Commit the removal of `dest_path` from `artifacts.git`, preserving prior history."""
        rel_dest = validate_path(dest_path)
        msg = commit_message(
            f"Delete artifact {artifact_id}",
            default=f"Delete artifact {artifact_id}",
            conversation_id=conversation_id,
        )
        args = [
            "python3",
            "-c",
            REMOVE_SCRIPT,
            self.bare,
            rel_dest,
            msg,
            HUB_BRANCH,
            IDENTITY_NAME,
            IDENTITY_EMAIL,
            str(PUBLISH_TRIES),
        ]
        code, stdout, stderr = await self.sandbox.run_raw(
            " ".join(shlex.quote(arg) for arg in args),
            session=ARTIFACT_SESSION,
            profile=Profile(github=False),
        )
        if code != 0:
            reason = (
                stderr.decode(errors="replace").strip() or stdout.decode(errors="replace").strip()
            )
            raise ArtifactGitError(reason or "Failed to delete artifact from git.")
