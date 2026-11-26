"""Shell commands in the dash-sandbox pod, run over ssh with the system client."""

import asyncio
import contextlib
import re
import shlex
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from pydantic import BaseModel

from dash.agent.workspace import SETUP_TIMEOUT_SECONDS, Profile, session_dir, setup_script

TIMEOUT_SECONDS = 90
OUTPUT_CHARS = 20_000
CONNECT_TIMEOUT_SECONDS = 10
GITHUB_TOKEN_PATH = "/run/secrets/github/token"  # noqa: S105 — a file path, not a secret
GITHUB_TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")
MASK = "***"
EXPORT_GITHUB_TOKEN = (
    f"[ -r {GITHUB_TOKEN_PATH} ] && "
    f'export GITHUB_TOKEN="$(cat {GITHUB_TOKEN_PATH})" GH_TOKEN="$(cat {GITHUB_TOKEN_PATH})"; '
)
READ_FILE_SCRIPT = (
    "import os, sys; "
    "rel, limit = sys.argv[1], int(sys.argv[2]); "
    "base = os.path.realpath('.'); "
    "target = os.path.realpath(rel); "
    "sys.exit('Path escapes workspace.') if os.path.commonpath([base, target]) != base else None; "
    "sys.exit('File not found.') if not os.path.isfile(target) else None; "
    "size = os.path.getsize(target); "
    "sys.exit(f'File is too large ({size} bytes; limit {limit}).') if size > limit else None; "
    "raw = open(target, 'rb').read(); "
    "sys.exit('Binary files cannot be read as UTF-8 text.') if b'\\x00' in raw else None; "
    "sys.stdout.write(raw.decode('utf-8'))"
)
WRITE_FILE_SCRIPT = (
    "import os, sys; "
    "rel, limit = sys.argv[1], int(sys.argv[2]); "
    "base = os.path.realpath('.'); "
    "target = os.path.realpath(os.path.join(base, rel)); "
    "sys.exit('Path escapes workspace.') if os.path.commonpath([base, target]) != base else None; "
    "data = sys.stdin.buffer.read(limit + 1); "
    "sys.exit(f'File is too large (limit {limit} bytes).') if len(data) > limit else None; "
    "os.makedirs(os.path.dirname(target), exist_ok=True); "
    "tmp = target + f'.tmp.{os.getpid()}'; "
    "open(tmp, 'wb').write(data); "
    "os.replace(tmp, target)"
)


class SandboxReadError(RuntimeError):
    """Raised when a sandbox workspace file cannot be read safely."""


class SandboxWriteError(RuntimeError):
    """Raised when a sandbox workspace file cannot be written safely."""


class SandboxIO(Protocol):
    """Runs commands and transfers raw file bytes with a sandbox session."""

    async def run(self, command: str, *, session: str, profile: Profile) -> "CommandResult": ...

    async def run_raw(
        self, command: str, *, session: str, profile: Profile, stdin: bytes | None = None
    ) -> tuple[int, bytes, bytes]: ...

    async def write_file(
        self, path: str, data: bytes, *, session: str, profile: Profile, max_bytes: int
    ) -> None: ...


def normalize_workspace_path(raw: str) -> str:
    """Return a clean relative POSIX path inside the workspace, or raise SandboxReadError."""
    cleaned = raw.strip()
    if not cleaned:
        raise SandboxReadError("Path cannot be empty.")
    if "\x00" in cleaned or "\\" in cleaned:
        raise SandboxReadError("Path contains unsupported characters.")
    if cleaned.startswith(("/", "~")):
        raise SandboxReadError("Path must be relative to the session workspace.")
    posix = PurePosixPath(cleaned)
    if any(part == ".." for part in posix.parts):
        raise SandboxReadError("Path cannot contain '..'.")
    normalized = posix.as_posix()
    if normalized in ("", "."):
        raise SandboxReadError("Path must name a file inside the workspace.")
    return normalized


class CommandResult(BaseModel):
    """What a sandbox command printed and how it ended."""

    exit_code: int | None
    output: str
    output_cut: bool = False
    timed_out: bool = False


def private_key_copy(key_path: Path) -> Path:
    """Copy the given key into a new directory only this process can read, and return the copy."""
    copy = Path(tempfile.mkdtemp(prefix="dash-ssh-")) / "id"
    copy.write_bytes(key_path.read_bytes())
    copy.chmod(0o600)
    return copy


@dataclass(frozen=True)
class Sandbox:
    """Where the sandbox listens and the key that opens it."""

    host: str
    port: int
    user: str
    key: Path

    def argv(self, command: str, session: str, profile: Profile) -> list[str]:
        """Return the ssh command line that sets up the session's workspace and runs the command."""
        token = EXPORT_GITHUB_TOKEN if profile.github else ""
        script = shlex.quote(setup_script(session, profile))
        setup = f"timeout -s KILL {SETUP_TIMEOUT_SECONDS} sh -c {script}"
        remote = (
            f"{token}{setup} && cd {shlex.quote(session_dir(session))} && "
            f"timeout -s KILL {TIMEOUT_SECONDS} sh -c {shlex.quote(command)}"
        )
        return [
            "ssh",
            "-i",
            str(self.key),
            "-p",
            str(self.port),
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            f"UserKnownHostsFile={self.key.parent / 'known_hosts'}",
            "-o",
            f"ConnectTimeout={CONNECT_TIMEOUT_SECONDS}",
            f"{self.user}@{self.host}",
            remote,
        ]

    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult:
        """Run the given command in the session's workspace and return its result."""
        process = await asyncio.create_subprocess_exec(
            *self.argv(command, session, profile),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(
                process.communicate(),
                SETUP_TIMEOUT_SECONDS + TIMEOUT_SECONDS + CONNECT_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
            return CommandResult(exit_code=None, output="", timed_out=True)
        text = GITHUB_TOKEN.sub(MASK, out.decode(errors="replace"))
        code = process.returncode
        return CommandResult(
            exit_code=code,
            output=text[:OUTPUT_CHARS],
            output_cut=len(text) > OUTPUT_CHARS,
            timed_out=code == 137,
        )

    async def run_raw(
        self, command: str, *, session: str, profile: Profile, stdin: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        """Run a command with optional stdin and return uncapped `(exit_code, stdout, stderr)`."""
        process = await asyncio.create_subprocess_exec(
            *self.argv(command, session, profile),
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(stdin),
                SETUP_TIMEOUT_SECONDS + TIMEOUT_SECONDS + CONNECT_TIMEOUT_SECONDS,
            )
        except TimeoutError as ex:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
            raise SandboxReadError("Sandbox command timed out.") from ex
        code = process.returncode if process.returncode is not None else 1
        return code, stdout, stderr

    async def read_file(self, path: str, *, session: str, profile: Profile, max_bytes: int) -> str:
        """Read a UTF-8 text file from the session workspace up to `max_bytes`."""
        rel = normalize_workspace_path(path)
        command = (
            f"python3 -c {shlex.quote(READ_FILE_SCRIPT)} "
            f"{shlex.quote(rel)} {shlex.quote(str(max_bytes))}"
        )
        code, stdout, stderr = await self.run_raw(command, session=session, profile=profile)
        if code != 0:
            reason = stderr.decode(errors="replace").strip() or "Could not read workspace file."
            raise SandboxReadError(GITHUB_TOKEN.sub(MASK, reason))
        if len(stdout) > max_bytes:
            raise SandboxReadError(f"File exceeds the {max_bytes}-byte limit.")
        return GITHUB_TOKEN.sub(MASK, stdout.decode("utf-8"))

    async def write_file(
        self, path: str, data: bytes, *, session: str, profile: Profile, max_bytes: int
    ) -> None:
        """Stream raw bytes over ssh stdin into a relative path in the session workspace."""
        rel = normalize_workspace_path(path)
        if len(data) > max_bytes:
            raise SandboxWriteError(f"File exceeds the {max_bytes}-byte limit.")
        command = (
            f"python3 -c {shlex.quote(WRITE_FILE_SCRIPT)} "
            f"{shlex.quote(rel)} {shlex.quote(str(max_bytes))}"
        )
        code, _stdout, stderr = await self.run_raw(
            command, session=session, profile=profile, stdin=data
        )
        if code != 0:
            reason = stderr.decode(errors="replace").strip() or "Could not write workspace file."
            raise SandboxWriteError(GITHUB_TOKEN.sub(MASK, reason))
