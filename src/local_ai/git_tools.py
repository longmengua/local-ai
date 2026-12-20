"""Scoped Git commands with explicit arguments and independent ref checks."""
import asyncio
import os
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import psutil

from local_ai.permissions import local_path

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
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("LOCAL_AI_DESKTOP_", "GIT_"))}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LITERAL_PATHSPECS="1",
               GIT_ALLOW_PROTOCOL="file:https:ssh", GIT_OPTIONAL_LOCKS="0")
    # Use an empty hooks path; repository hooks and signing are outside this tool's scope.
    process = await asyncio.create_subprocess_exec(
        executable, "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
        "-c", "commit.gpgSign=false", *args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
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


async def stage(root: Path, scope: Path, files: list[str], eligible: dict[Path, str]) -> dict[str, Any]:
    if not files:
        raise ValueError("Specify the exact files to stage")
    paths = [safe_relative(value) for value in files]
    for relative in paths:
        path = local_path(scope, str(root / relative))
        if path not in eligible or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            raise PermissionError("File has prior changes or was not verified for this task")
        payload = path.read_bytes()
        import hashlib
        if hashlib.sha256(payload).hexdigest() != eligible[path] or CREDENTIAL.search(payload):
            raise PermissionError("File changed after verification or appears to contain credentials")
    return await git(root, "add", "--", *paths)


async def commit(root: Path, scope: Path, files: list[str], eligible: dict[Path, str], message: str) -> dict[str, Any]:
    if not message.strip() or not files:
        raise ValueError("Specify the commit message and exact paths")
    expected = sorted(safe_relative(value) for value in files)
    staged = sorted(filter(None, (await checked(root, "diff", "--cached", "--name-only", "-z")).split("\0")))
    if not set(staged).issubset(expected):
        raise PermissionError("The index contains other staged changes")
    result = await stage(root, scope, expected, eligible)
    if not result["verified"]:
        return result
    previous = (await checked(root, "rev-parse", "HEAD")).strip()
    result = await git(root, "commit", "-m", message)
    if result["verified"]:
        head = (await checked(root, "rev-parse", "HEAD")).strip()
        changed = sorted(filter(None, (await checked(root, "diff", "--name-only", "-z", previous, head)).split("\0")))
        result.update(verified=head != previous and changed == expected, commit=head, paths=changed)
    return result
