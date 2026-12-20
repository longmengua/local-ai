"""Structured workspace operations with byte-level verification."""

import asyncio
import base64
import codecs
import difflib
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import psutil
from pydantic import BaseModel, ConfigDict, Field

from local_ai import git_tools
from local_ai.browser_tools import DesktopBrowser
from local_ai.events import Journal
from local_ai.permissions import local_path
from local_ai.project_discovery import discover

LIMIT = 512 * 1024
ABSENT = git_tools.ABSENT
QUOTED = re.compile(r"「([^」\r\n]+)」|\x60([^\x60\r\n]+)\x60|\"([^\"\r\n]+)\"")


def digest(data: bytes | None) -> str:
    return ABSENT if data is None else hashlib.sha256(data).hexdigest()


def read_bytes(path: Path) -> bytes:
    with path.open("rb") as file:
        data = file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("File exceeds the workspace tool size limit")
    return data


def optional_bytes(path: Path) -> bytes | None:
    try:
        return read_bytes(path)
    except FileNotFoundError:
        return None


def encoding_of(data: bytes, requested: str | None) -> tuple[str, bytes]:
    for bom, name in ((codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
                      (codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                      (codecs.BOM_UTF16_BE, "utf-16-be")):
        if data.startswith(bom):
            if requested and codecs.lookup(requested).name != name:
                raise ValueError("Requested encoding disagrees with the file BOM")
            return name, bom
    if b"\0" in data and not requested:
        raise ValueError("Specify the encoding for a file with NUL bytes and no BOM")
    return requested or "utf-8", b""


def atomic(path: Path, old: bytes | None, new: bytes | None) -> None:
    if optional_bytes(path) != old:
        raise ValueError("File changed since it was read")
    if new is None:
        path.unlink()
        return
    if len(new) > LIMIT:
        raise ValueError("Result exceeds the workspace tool size limit")
    fd, name = tempfile.mkstemp(prefix=".local-ai-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(new)
            file.flush()
            os.fsync(file.fileno())
        if old is not None:
            shutil.copymode(path, name)
        if optional_bytes(path) != old:
            raise ValueError("File changed while preparing the write")
        if old is None:
            # An exclusive link publishes a new file without replacing a concurrent creation.
            os.link(name, path)
        else:
            os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PathArgs(Args):
    path: str = "."


class Read(PathArgs):
    encoding: str | None = None
    start_line: int = Field(default=1, ge=1)
    max_lines: int = Field(default=160, ge=1, le=400)


class Search(PathArgs):
    query: str = Field(min_length=1, max_length=512)


class Create(PathArgs):
    text: str
    encoding: str = "utf-8"


class Hunk(Args):
    start_line: int = Field(ge=1)
    old_lines: list[str] = Field(min_length=1, max_length=400)
    new_lines: list[str] = Field(max_length=400)


class Patch(PathArgs):
    sha256: str
    encoding: str | None = None
    hunks: list[Hunk] = Field(min_length=1, max_length=32)


class Replace(PathArgs):
    sha256: str
    encoding: str | None = None
    old: str = Field(min_length=1)
    new: str


class Transfer(PathArgs):
    destination: str


class Command(Args):
    executable: str = Field(min_length=1, max_length=260)
    arguments: list[str] = Field(default_factory=list, max_length=40)
    cwd: str = "."
    seconds: int = Field(default=50, ge=1, le=100)


class GitOperation(PathArgs):
    action: Literal["status", "diff", "log", "branch", "switch", "clone", "fetch", "pull", "add", "commit", "push"]
    paths: list[str] = Field(default_factory=list, max_length=50)
    branch: str = ""
    remote: str = "origin"
    url: str = ""
    message: str = Field(default="", max_length=1000)


class ProjectQuery(PathArgs):
    name: str = Field(min_length=1, max_length=160)
    depth: int = Field(default=3, ge=0, le=5)


class ProcessId(Args):
    process_id: str


class BrowserUrl(Args):
    url: str


class BrowserTarget(Args):
    selector: str = Field(min_length=1, max_length=240)


class BrowserFill(BrowserTarget):
    value: str = Field(max_length=8000)


class BrowserDownload(BrowserTarget):
    path: str


class WindowTarget(ProcessId):
    handle: int = Field(gt=0)


class WindowControl(WindowTarget):
    control_id: str = Field(min_length=1, max_length=200)


class WindowFill(WindowControl):
    value: str = Field(max_length=8000)


def split_line(line: str) -> tuple[str, str]:
    body = line.rstrip("\r\n")
    return body, line[len(body):]


def diff_text(path: Path, before: str, after: str) -> str:
    return "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                           f"a/{path.name}", f"b/{path.name}", lineterm=""))[:12000]


def patch_text(text: str, hunks: list[Hunk]) -> str:
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)
    default_end = next((ending for line in lines if (ending := split_line(line)[1])), "\n")
    # Validate all ranges against the same snapshot before applying any hunk.
    end = 0
    for hunk in sorted(hunks, key=lambda part: part.start_line):
        start = hunk.start_line - 1
        if start < end or any("\r" in s or "\n" in s for s in (*hunk.old_lines, *hunk.new_lines)):
            raise ValueError("Overlapping ranges or a line containing a newline")
        end = start + len(hunk.old_lines)
        if [split_line(line)[0] for line in lines[start:end]] != hunk.old_lines:
            raise ValueError("Selected lines do not exactly match the file")
    for hunk in sorted(hunks, key=lambda part: part.start_line, reverse=True):
        start = hunk.start_line - 1
        end = start + len(hunk.old_lines)
        endings = [split_line(line)[1] for line in lines[start:end]]
        new_lines = []
        for index, line in enumerate(hunk.new_lines):
            ending = endings[index] if index < len(endings) else default_end
            if index < len(hunk.new_lines) - 1 and not ending:
                ending = default_end
            if endings and end == len(lines) and index == len(hunk.new_lines) - 1:
                ending = endings[-1]
            new_lines.append(line + ending)
        lines[start:end] = new_lines
    return "".join(lines)


@dataclass
class Tool:
    name: str
    description: str
    schema: type[Args]
    effect: Literal["read", "write", "restricted"]
    timeout: int
    invoke: Callable[..., Awaitable[dict[str, Any]]]
    verify: Callable[[dict[str, Any]], bool] = lambda result: result.get("verified") is True

    def spec(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                     "parameters": self.schema.model_json_schema()}}


class WorkspaceTools:
    def __init__(self, root: Path, journal: Journal, session: str, state_root: Path):
        self.root = root.resolve()
        self.journal = journal
        self.session = session
        self.state_root = state_root.resolve()
        self.processes: dict[str, tuple[asyncio.subprocess.Process, Any, Path]] = {}
        self.browser = DesktopBrowser(self.state_root / f"chrome-{session}")
        self.task_root = self.root
        self.references: dict[str, str] = {}
        self.explicit_targets: tuple[str, ...] = ()
        self.git_eligible = journal.git_edits(session)
        self.git_push = False
        methods = [
            Tool("git", "Inspect repo status, branch, remote and diff. Stage verified edits, commit or perform scoped Git operations.",
                 GitOperation, "restricted", 110, self.run_git),
            Tool("find_project", "Find a named project and its build files below a scoped directory",
                 ProjectQuery, "read", 20, self.find_project),
            Tool("list_files", "List names in a directory", PathArgs, "read", 5, self.list_files),
            Tool("search_files", "Find literal text in local UTF-8 files", Search, "read", 8, self.search),
            Tool("read_file", "Read text, exact lines, and SHA-256 before editing", Read, "read", 5, self.read),
            Tool("create_directory", "Create a directory with an existing parent", PathArgs, "write", 5, self.mkdir),
            Tool("create_file", "Create a new text file, without overwriting", Create, "write", 5, self.create),
            Tool("patch_file", "Replace exact lines using hunks and the latest SHA-256. Supply line text without newline characters.",
                 Patch, "write", 5, self.patch),
            Tool("replace_text", "Replace a unique literal span using the latest SHA-256", Replace, "write", 5, self.replace),
            Tool("copy_file", "Copy a file byte-for-byte to a new location", Transfer, "write", 5, self.copy),
            Tool("move_file", "Move a file to a new location", Transfer, "restricted", 5, self.move),
            Tool("remove_file", "Delete one file after keeping an undo snapshot", PathArgs, "restricted", 5, self.remove),
            Tool("compare_files", "Measure equality and show a diff of two files", Transfer, "read", 5, self.compare),
            Tool("restore_file", "Undo the latest change to a file, preserving exact original bytes", PathArgs, "write", 5, self.restore),
            Tool("run_command", "Run a foreground executable with separate arguments and a working directory", Command,
                 "restricted", 110, self.run),
            Tool("start_process", "Start an executable in the background and return an owned process ID", Command,
                 "restricted", 8, self.start),
            Tool("read_process_log", "Read the output of an owned process", ProcessId, "read", 5, self.log),
            Tool("stop_process", "Stop a process created by this conversation", ProcessId, "write", 10, self.stop),
        ]
        if find_spec("playwright") is not None:
            methods.extend((
                Tool("browser_navigate", "Open an HTTP(S) address in a dedicated Chrome tab", BrowserUrl,
                     "restricted", 30, self.browser_navigate),
                Tool("browser_read", "Read the visible text of the current verified tab", Args, "read", 8, self.browser_read),
                Tool("browser_fill", "Fill a uniquely selected field and verify its value", BrowserFill,
                     "restricted", 10, self.browser_fill),
                Tool("browser_click", "Click a uniquely selected DOM element and read the result", BrowserTarget,
                     "restricted", 10, self.browser_click),
                Tool("browser_download", "Download a same-origin file to a new workspace path", BrowserDownload,
                     "restricted", 15, self.browser_download),
            ))
        if os.name == "nt":
            methods.extend((
                Tool("window_find", "Identify the main window of an owned process", ProcessId, "read", 8, self.window_find),
                Tool("window_read", "Read UI Automation controls from the verified owned window", WindowTarget,
                     "read", 8, self.window_read),
                Tool("window_focus", "Focus the verified owned window and observe foreground state", WindowTarget,
                     "restricted", 8, self.window_focus),
                Tool("window_fill", "Set a UI Automation value in the focused owned window", WindowFill,
                     "restricted", 8, self.window_fill),
                Tool("window_invoke", "Invoke an unambiguous accessible control in the focused owned window", WindowControl,
                     "restricted", 10, self.window_invoke),
            ))
        self.registry = {tool.name: tool for tool in methods}

    def bind(self, prompt: str) -> dict[str, str]:
        self.git_push = False
        paths: list[str] = []
        directories: list[Path] = []
        for groups in QUOTED.findall(prompt):
            value = next((group for group in groups if group), "")
            try:
                candidate = local_path(self.root, value)
            except (ValueError, OSError):
                continue
            if candidate.is_dir():
                directories.append(candidate)
            elif candidate.is_file() or (candidate.suffix and candidate.parent.is_dir()):
                paths.append(value)
        self.task_root = directories[0] if len(set(directories)) == 1 and not paths else self.root
        # Keep known references across turns, but restrict exact-target checks to this request.
        self.explicit_targets = tuple(dict.fromkeys(paths))
        for value in paths:
            if value not in self.references.values() and len(self.references) < 80:
                self.references[f"@{len(self.references) + 1}"] = value
        return {key: value for key, value in self.references.items() if value in paths}

    def path(self, value: str, external: bool, *, write: bool = False) -> Path:
        alias = self.references.get(value)
        value = alias or value
        first = Path(value).parts[:1]
        prefix = self.task_root.relative_to(self.root).parts[:1]
        base = self.root if alias or (prefix and first == prefix) else self.task_root
        path = local_path(base, value, external=external or base != self.root)
        if not external and not path.is_relative_to(self.root):
            raise PermissionError("Path is outside the selected workspace")
        if path.is_relative_to(self.state_root):
            raise PermissionError("Agent private state is unavailable to tools")
        if write and self.explicit_targets:
            authoritative = {local_path(self.root, item, external=external) for item in self.explicit_targets}
            if path not in authoritative:
                # The user, not the decoded filename, determines a single explicit target. Never
                # infer a path across directories or allow a guessed name to replace an existing sibling.
                only = next(iter(authoritative)) if len(authoritative) == 1 else None
                if only is None or path.parent != only.parent or path.exists():
                    aliases = ", ".join(key for key, item in self.references.items() if item in self.explicit_targets)
                    raise ValueError(f"Path differs from the explicitly named file. Use an exact reference ({aliases}).")
                path = only
        return path

    async def write(self, path: Path, old: bytes | None, new: bytes | None, diff: str = "") -> dict[str, Any]:
        tracked = await self.git_edit_state(path, digest(old))
        revision = self.journal.snapshot(self.session, path, old, digest(new))
        try:
            atomic(path, old, new)
        except (OSError, ValueError):
            self.journal.forget(revision)
            raise
        observed = optional_bytes(path)
        if observed == new:
            self.record_git_edit(path, tracked, digest(observed))
        return {"verified": observed == new, "path": str(path), "before_sha256": digest(old),
                "after_sha256": digest(observed), "diff": diff}

    async def find_project(self, args: ProjectQuery, external: bool) -> dict[str, Any]:
        return await asyncio.to_thread(discover, self.path(args.path, external), args.name.strip(), args.depth)

    async def git_edit_state(self, path: Path, before: str) -> git_tools.GitEdit | None:
        try:
            repo = await git_tools.repository(path.parent, self.root)
            relative = git_tools.safe_relative(path.relative_to(repo).as_posix())
            index = await git_tools.index_entry(repo, relative)
            previous = self.git_eligible.get(path)
            if previous:
                return previous if previous.current == before and previous.index == index else None
            dirty = await git_tools.checked(repo, "status", "--porcelain=v1", "--untracked-files=all",
                                           "--ignored=matching", "--", relative)
            return git_tools.GitEdit(before, before, index) if not dirty else None
        except (OSError, ValueError, TimeoutError):
            return None

    def record_git_edit(self, path: Path, eligible: git_tools.GitEdit | None, after: str) -> None:
        record = git_tools.GitEdit(eligible.baseline, after, eligible.index) if eligible else None
        self.journal.save_git_edit(self.session, path, record)
        if record:
            self.git_eligible[path] = record
        else:
            self.git_eligible.pop(path, None)

    async def run_git(self, args: GitOperation, external: bool) -> dict[str, Any]:
        path = self.path(args.path, False)
        action = args.action
        if action == "clone":
            if path.exists():
                raise ValueError("Clone destination must not already exist")
            source = git_tools.remote_url(args.url, self.root)
            result = await git_tools.git(path.parent, "clone", "--", source, str(path), timeout=95)
            result["verified"] = result["verified"] and (path / ".git").exists()
            return result
        root = await git_tools.repository(path, self.root)
        status = await git_tools.checked(root, "status", "--porcelain=v1", "--branch")
        if action == "status":
            return {"verified": True, "repository": str(root), "status": status,
                    "remotes": await git_tools.checked(root, "remote")}
        if action == "diff":
            return await git_tools.git(root, "diff", "HEAD", "--no-ext-diff", "--no-textconv", "--",
                                       *[git_tools.safe_relative(item) for item in args.paths])
        if action == "log":
            return await git_tools.git(root, "log", "-10", "--oneline")
        if action == "branch":
            if not args.branch:
                return await git_tools.git(root, "branch", "--list")
            return await git_tools.git(root, "branch", git_tools.ref_name(args.branch))
        if action == "switch":
            if len(status.splitlines()) > 1:
                raise PermissionError("The worktree contains changes. Switching branches was refused.")
            return await git_tools.git(root, "switch", git_tools.ref_name(args.branch))
        if action in {"add", "commit"}:
            return await self.git_mutation(args, root)
        remote = git_tools.ref_name(args.remote)
        remote_target = git_tools.remote_url((await git_tools.checked(root, "remote", "get-url", remote)).strip(), self.root)
        if action == "fetch":
            return await git_tools.git(root, "fetch", "--no-tags", remote, timeout=95)
        if action == "pull":
            if len(status.splitlines()) > 1:
                raise PermissionError("The worktree contains changes. Pull was refused.")
            return await git_tools.git(root, "pull", "--ff-only", remote, git_tools.ref_name(args.branch), timeout=95)
        if not self.git_push:
            raise PermissionError("This task does not explicitly authorize a Git push")
        branch = git_tools.ref_name(args.branch)
        push_target = git_tools.remote_url((await git_tools.checked(root, "remote", "get-url", "--push", remote)).strip(), self.root)
        if push_target != remote_target:
            raise PermissionError("The push URL differs from the configured fetch URL")
        result = await git_tools.git(root, "push", remote, f"HEAD:refs/heads/{branch}", timeout=95)
        if result["verified"]:
            head = (await git_tools.checked(root, "rev-parse", "HEAD")).strip()
            ref = (await git_tools.checked(root, "ls-remote", "--exit-code", remote, f"refs/heads/{branch}")).strip()
            result.update(verified=ref == f"{head}\trefs/heads/{branch}", remote_ref=ref)
        return result

    async def git_mutation(self, args: GitOperation, root: Path) -> dict[str, Any]:
        previous = self.git_eligible.copy()
        try:
            if args.action == "add":
                return await git_tools.stage(root, self.root, args.paths, self.git_eligible)
            return await git_tools.commit(root, self.root, args.paths, self.git_eligible, args.message)
        finally:
            for path in previous.keys() | self.git_eligible.keys():
                entry = self.git_eligible.get(path)
                if entry != previous.get(path):
                    self.journal.save_git_edit(self.session, path, entry)

    async def list_files(self, args: PathArgs, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external)
        return {"verified": True, "entries": sorted(item.name for item in path.iterdir())[:150]}

    async def search(self, args: Search, external: bool) -> dict[str, Any]:
        root = self.path(args.path, external)
        matches: list[dict[str, Any]] = []
        examined = 0
        for current, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if not name.startswith(".")]
            for name in files:
                examined += 1
                if examined > 400 or len(matches) >= 30:
                    return {"verified": True, "matches": matches, "truncated": True}
                try:
                    path = self.path(str(Path(current) / name), True)
                    text = read_bytes(path).decode("utf-8-sig")
                except (OSError, ValueError):
                    continue
                for index, line in enumerate(text.splitlines(), 1):
                    if args.query in line:
                        matches.append({"path": str(path), "line": index, "text": line[:400]})
                        if len(matches) >= 30:
                            break
        return {"verified": True, "matches": matches}

    async def read(self, args: Read, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external, write=True)
        raw = read_bytes(path)
        encoding, bom = encoding_of(raw, args.encoding)
        text = raw[len(bom):].decode(encoding)
        lines = text.splitlines(keepends=True)
        start = args.start_line - 1
        selection = "".join(lines[start:start + args.max_lines])
        return {"verified": True, "path": str(path), "sha256": digest(raw), "encoding": encoding,
                "bom": bool(bom), "start_line": args.start_line, "line_count": len(lines), "text": selection[:12000],
                "truncated": start + args.max_lines < len(lines) or len(selection) > 12000}

    async def mkdir(self, args: PathArgs, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external)
        path.mkdir()
        return {"verified": path.is_dir(), "path": str(path)}

    async def create(self, args: Create, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external, write=True)
        return await self.write(path, None, args.text.encode(args.encoding), diff_text(path, "", args.text))

    async def patch(self, args: Patch, external: bool) -> dict[str, Any]:
        return await self.modify(args, external, lambda text: patch_text(text, args.hunks))

    async def replace(self, args: Replace, external: bool) -> dict[str, Any]:
        def transform(text: str) -> str:
            if text.count(args.old) != 1:
                raise ValueError("Literal span must occur exactly once")
            return text.replace(args.old, args.new, 1)
        return await self.modify(args, external, transform)

    async def modify(self, args: Patch | Replace, external: bool, transform: Callable[[str], str]) -> dict[str, Any]:
        path = self.path(args.path, external, write=True)
        raw = read_bytes(path)
        if digest(raw) != args.sha256:
            raise ValueError("Stale SHA-256. Read the current file again before editing.")
        encoding, bom = encoding_of(raw, args.encoding)
        original = raw[len(bom):].decode(encoding)
        revised = transform(original)
        if revised == original:
            raise ValueError("The proposed change has no effect")
        return await self.write(path, raw, bom + revised.encode(encoding), diff_text(path, original, revised))

    async def copy(self, args: Transfer, external: bool) -> dict[str, Any]:
        return await self.write(self.path(args.destination, external), None, read_bytes(self.path(args.path, external)))

    async def move(self, args: Transfer, external: bool) -> dict[str, Any]:
        origin, destination = self.path(args.path, external), self.path(args.destination, external)
        original = read_bytes(origin)
        copied = await self.write(destination, None, original)
        if not copied["verified"]:
            return copied
        removed = await self.write(origin, original, None)
        return {**copied, "verified": removed["verified"], "removed_path": str(origin)}

    async def remove(self, args: PathArgs, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external)
        return await self.write(path, read_bytes(path), None)

    async def compare(self, args: Transfer, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external)
        old, new = read_bytes(path), read_bytes(self.path(args.destination, external))
        return {"verified": True, "identical": old == new, "first_sha256": digest(old), "second_sha256": digest(new),
                "diff": diff_text(path, old.decode("utf-8-sig", "replace"), new.decode("utf-8-sig", "replace"))}

    async def restore(self, args: PathArgs, external: bool) -> dict[str, Any]:
        path = self.path(args.path, external, write=True)
        previous = self.journal.previous(self.session, path)
        if previous is None:
            raise ValueError("No undo snapshot in this conversation")
        revision, original, expected = previous
        current = optional_bytes(path)
        if digest(current) != expected:
            raise ValueError("The file was changed after the recorded edit. Undo would overwrite that change.")
        tracked = await self.git_edit_state(path, digest(current))
        atomic(path, current, original)
        observed = optional_bytes(path)
        if observed == original:
            self.journal.forget(revision)
            self.record_git_edit(path, tracked, digest(observed))
        return {"verified": observed == original, "path": str(path), "original_sha256": digest(original),
                "restored_sha256": digest(observed)}

    async def spawn(self, args: Command, external: bool, output: Any) -> asyncio.subprocess.Process:
        executable = args.executable
        if os.name == "nt" and Path(executable).suffix.lower() in {".bat", ".cmd"}:
            raise ValueError("Execute scripts through an explicitly named interpreter")
        options: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {"start_new_session": True}
        child_environment = {key: value for key, value in os.environ.items()
                             if key.upper() not in {"LOCAL_AI_DESKTOP_ACCESS", "LOCAL_AI_DESKTOP_HOST",
                                                    "LOCAL_AI_DESKTOP_STATE"}}
        return await asyncio.create_subprocess_exec(
            executable, *args.arguments, cwd=self.path(args.cwd, external), env=child_environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=output, stderr=asyncio.subprocess.PIPE if output == asyncio.subprocess.PIPE else output, **options,
        )

    @staticmethod
    async def terminate(process: asyncio.subprocess.Process) -> None:
        if process.returncode is not None:
            return
        try:
            children = psutil.Process(process.pid).children(recursive=True)
            for child in reversed(children):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            process.kill()
        except (ProcessLookupError, psutil.NoSuchProcess):
            pass
        await asyncio.wait_for(process.wait(), timeout=5)

    async def run(self, args: Command, external: bool) -> dict[str, Any]:
        process = await self.spawn(args, external, asyncio.subprocess.PIPE)

        async def drain(reader: asyncio.StreamReader | None) -> bytes:
            collected = b""
            if reader is not None:
                while chunk := await reader.read(8192):
                    collected = (collected + chunk)[-24000:]
            return collected

        tasks = [asyncio.create_task(drain(process.stdout)), asyncio.create_task(drain(process.stderr))]
        timed_out = False
        try:
            await asyncio.wait_for(process.wait(), args.seconds)
            stdout, stderr = await asyncio.wait_for(asyncio.gather(*tasks), 5)
        except TimeoutError:
            timed_out = True
            await self.terminate(process)
            stdout, stderr = [task.result() if task.done() and not task.cancelled() else b"" for task in tasks]
        except asyncio.CancelledError:
            await self.terminate(process)
            raise
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return {"verified": not timed_out and process.returncode == 0, "exit_code": process.returncode,
                "timed_out": timed_out, "stdout": stdout.decode("utf-8", "replace"),
                "stderr": stderr.decode("utf-8", "replace"), "command": [args.executable, *args.arguments],
                "cwd": str(self.path(args.cwd, external))}

    async def start(self, args: Command, external: bool) -> dict[str, Any]:
        identifier = uuid4().hex
        path = self.state_root / f"process-{identifier}.log"
        output = path.open("xb")
        try:
            process = await self.spawn(args, external, output)
        except BaseException:
            output.close()
            raise
        self.processes[identifier] = process, output, path
        return {"verified": process.returncode is None, "process_id": identifier, "pid": process.pid}

    async def log(self, args: ProcessId, _external: bool) -> dict[str, Any]:
        process, _, path = self.processes[args.process_id]
        with path.open("rb") as log:
            log.seek(max(0, path.stat().st_size - 16000))
            text = log.read(16000).decode("utf-8", "replace")
        return {"verified": True, "exit_code": process.returncode, "output": text}

    async def stop(self, args: ProcessId, _external: bool) -> dict[str, Any]:
        process, buffer, _ = self.processes[args.process_id]
        await self.terminate(process)
        buffer.close()
        return {"verified": process.returncode is not None, "exit_code": process.returncode}

    async def stop_all(self) -> None:
        await asyncio.gather(*(self.stop(ProcessId(process_id=key), False) for key in self.processes),
                             self.browser.close(), return_exceptions=True)

    async def browser_navigate(self, args: BrowserUrl, _external: bool) -> dict[str, Any]:
        return await self.browser.navigate(args.url)

    async def browser_read(self, _args: Args, _external: bool) -> dict[str, Any]:
        return await self.browser.inspect()

    async def browser_fill(self, args: BrowserFill, _external: bool) -> dict[str, Any]:
        return await self.browser.fill(args.selector, args.value)

    async def browser_click(self, args: BrowserTarget, _external: bool) -> dict[str, Any]:
        return await self.browser.click(args.selector)

    async def browser_download(self, args: BrowserDownload, external: bool) -> dict[str, Any]:
        target = self.path(args.path, external)
        if target.exists():
            raise ValueError("Download destination already exists")
        return await self.write(target, None, await self.browser.download(args.selector))

    async def window(self, args: ProcessId, operation: str) -> dict[str, Any]:
        process = self.processes[args.process_id][0]
        if process.returncode is not None:
            raise ValueError("The owned process has exited")
        command = base64.b64encode(json.dumps({**args.model_dump(exclude={"process_id"}), "pid": process.pid,
                                               "operation": operation}).encode()).decode()
        script = Path(__file__).with_name("desktop_web") / "windows_surface.ps1"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = await self.run(Command(executable=str(shell), arguments=["-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "RemoteSigned", "-File", str(script), "-Payload", command], seconds=6), False)
        if not result["verified"]:
            raise ValueError(str(result.get("stderr", "UI Automation failed"))[-800:])
        return dict(json.loads(result["stdout"]))

    async def window_find(self, args: ProcessId, _external: bool) -> dict[str, Any]:
        return await self.window(args, "list")

    async def window_read(self, args: WindowTarget, _external: bool) -> dict[str, Any]:
        return await self.window(args, "read")

    async def window_focus(self, args: WindowTarget, _external: bool) -> dict[str, Any]:
        return await self.window(args, "focus")

    async def window_fill(self, args: WindowFill, _external: bool) -> dict[str, Any]:
        return await self.window(args, "fill")

    async def window_invoke(self, args: WindowControl, _external: bool) -> dict[str, Any]:
        before = await self.window(args, "read")
        invoked = await self.window(args, "invoke")
        after = await self.window(args, "read")
        return {**invoked, "verified": before != after, "observation": after}


def tool_fingerprint(name: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([name, args], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
