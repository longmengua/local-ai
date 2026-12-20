"""Scoped Git commands with explicit arguments and independent ref checks."""
import asyncio
import hashlib
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import psutil

from local_ai.permissions import local_path

ABSENT = "absent"
SENSITIVE = {".env", ".git", ".ssh", ".aws", ".runtime", ".venv", "secrets", "credentials"}
SENSITIVE_EXT = {".pem", ".key", ".p12", ".pfx", ".kdbx", ".sqlite", ".db"}
CREDENTIAL = re.compile(rb"-----BEGIN [^\r\n]{1,40}PRIVATE KEY-----|(?:github_pat_|ghp_)[A-Za-z0-9_]{20,}")


def safe_relative(value: str) -> str:
    value = value.replace("\\", "/")
    path = PurePosixPath(value)
    if (path.is_absolute() or str(path) in {"", "."} or ".." in path.parts or ":" in value or value.startswith("-")
            or any(part.casefold() in SENSITIVE or part.casefold().startswith(".env.") for part in path.parts)
            or path.suffix.casefold() in SENSITIVE_EXT):
        raise PermissionError("Git path is outside scope or may contain secrets")
    return path.as_posix()


async def git(cwd: Path, *args: str, timeout: int = 30) -> dict[str, Any]:
    executable = shutil.which("git")
    if executable is None:
        raise ValueError("Git is not installed")
    # Workspace selection controls repository routing. Git keeps its configured
    # hooks, signing, filters, and credential helpers.
    routing = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
               "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_QUARANTINE_PATH",
               "GIT_NAMESPACE"}
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in routing and not key.upper().startswith("LOCAL_AI_DESKTOP_")}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LITERAL_PATHSPECS="1")
    env.setdefault("GIT_ALLOW_PROTOCOL", "file:https:ssh")
    process = await asyncio.create_subprocess_exec(
        executable, *args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            try:
                for child in psutil.Process(process.pid).children(recursive=True):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                process.kill()
            except (ProcessLookupError, psutil.NoSuchProcess):
                pass
            await process.wait()
        raise
    return {"verified": process.returncode == 0, "exit_code": process.returncode, "command": ["git", *args],
            "cwd": str(cwd), "stdout": stdout.decode("utf-8", errors="replace")[:36000],
            "stderr": stderr.decode("utf-8", errors="replace")[:8000]}


async def checked(cwd: Path, *args: str) -> str:
    result = await git(cwd, *args)
    if not result["verified"]:
        raise ValueError(result["stderr"] or "Git could not verify the repository")
    return str(result["stdout"])


async def repository(path: Path, scope: Path) -> Path:
    answer = await checked(path, "rev-parse", "--show-toplevel")
    return local_path(scope, answer.strip())


def remote_url(value: str, scope: Path) -> str:
    if value.startswith(("https://", "ssh://")):
        parsed = urlsplit(value)
        if not parsed.hostname or parsed.password or (parsed.scheme == "https" and parsed.username) or parsed.query:
            raise PermissionError("Remote URLs must not carry credentials")
        return value
    if re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:[A-Za-z0-9._/-]+", value):
        return value
    return str(local_path(scope, value))


def ref_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,159}", value) or ".." in value or value.endswith(".lock"):
        raise ValueError("Invalid Git remote or branch")
    return value


@dataclass(frozen=True)
class GitEdit:
    baseline: str
    current: str
    index: str


async def index_entry(root: Path, relative: str) -> str:
    return await checked(root, "ls-files", "--stage", "-z", "--", relative)


def read_hash(path: Path) -> tuple[str, bytes | None]:
    try:
        with path.open("rb") as file:
            payload = file.read(2 * 1024 * 1024 + 1)
    except FileNotFoundError:
        return ABSENT, None
    if len(payload) > 2 * 1024 * 1024:
        raise PermissionError("File exceeds the Git staging verification limit")
    return hashlib.sha256(payload).hexdigest(), payload


async def stage(root: Path, scope: Path, files: list[str], eligible: dict[Path, GitEdit]) -> dict[str, Any]:
    if not files:
        raise ValueError("Specify the exact files to stage")
    paths = [safe_relative(value) for value in files]
    observed: dict[Path, GitEdit] = {}
    for relative in paths:
        path = local_path(scope, str(root / relative))
        record = eligible.get(path)
        if record is None:
            raise PermissionError("File has prior changes or was not verified in this conversation")
        actual, payload = read_hash(path)
        current_index = await index_entry(root, relative)
        if actual != record.current or current_index != record.index or (payload is not None and CREDENTIAL.search(payload)):
            raise PermissionError("File or index changed after verification, or the file appears to contain credentials")
        if actual == ABSENT and not current_index:
            continue
        observed[path] = record
    if not observed:
        return {"verified": True, "exit_code": 0, "paths": [], "changed": False}
    staged_paths = [path.relative_to(root).as_posix() for path in observed]
    result = await git(root, "add", "-A", "--", *staged_paths)
    if result["verified"]:
        for relative in staged_paths:
            path = local_path(scope, str(root / relative))
            record = observed[path]
            actual, _ = read_hash(path)
            if actual != record.current:
                result.update(verified=False, stderr="File changed while staging. Inspect the index before continuing.")
                continue
            observed[path] = GitEdit(record.baseline, actual, await index_entry(root, relative))
        if result["verified"]:
            eligible.update(observed)
    return result


async def commit(root: Path, scope: Path, files: list[str], eligible: dict[Path, GitEdit], message: str) -> dict[str, Any]:
    if not message.strip() or not files:
        raise ValueError("Specify the commit message and exact paths")
    expected = sorted({safe_relative(value) for value in files})
    staged = sorted(filter(None, (await checked(root, "diff", "--cached", "--no-renames", "--name-only", "-z")).split("\0")))
    if not set(staged).issubset(expected):
        raise PermissionError("The index contains other staged changes")
    result = await stage(root, scope, expected, eligible)
    if not result["verified"]:
        return result
    staged = sorted(filter(None, (await checked(root, "diff", "--cached", "--no-renames", "--name-only", "-z")).split("\0")))
    if staged != expected:
        raise PermissionError("The staged paths differ from the requested commit")
    previous = await git(root, "rev-parse", "--verify", "HEAD")
    result = await git(root, "commit", "-m", message)
    if result["verified"]:
        head = (await checked(root, "rev-parse", "HEAD")).strip()
        changed = sorted(filter(None, (await checked(root, "diff-tree", "--root", "--no-commit-id",
                                                    "--no-renames", "--name-only", "-r", "-z", head)).split("\0")))
        result.update(verified=head != previous["stdout"].strip() and changed == expected, commit=head, paths=changed)
        for relative in changed:
            eligible.pop(local_path(scope, str(root / relative)), None)
    return result
