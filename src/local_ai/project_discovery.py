"""Bounded project discovery within an explicitly selected ancestor."""
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

BUILD_MARKERS = {"pom.xml", "mvnw.cmd", "mvnw", "build.gradle", "build.gradle.kts", "gradlew",
                 "package.json", "pyproject.toml", "Cargo.toml", "go.mod"}
DIRECTORY_LIMIT = 1600


def discover(parent: Path, name: str, depth: int) -> dict[str, Any]:
    git = shutil.which("git")
    expected = name.casefold()
    queue = [(parent, 0)]
    matches: list[dict[str, Any]] = []
    inspected = 0
    while queue and inspected < DIRECTORY_LIMIT and len(matches) < 20:
        folder, level = queue.pop()
        inspected += 1
        try:
            entries = sorted(folder.iterdir(), key=lambda entry: entry.name.casefold())
        except OSError:
            continue
        names = {entry.name for entry in entries}
        build = sorted(file for file in names if file in BUILD_MARKERS or file.endswith((".sln", ".csproj")))
        if (expected in folder.name.casefold()) and (".git" in names or build):
            matches.append({"path": str(folder), "git_root": ".git" in names, "build": build,
                            "rules": [file for file in ("AGENTS.md", "CONTRIBUTING.md", "README.md") if file in names]})
        if level >= depth:
            continue
        candidates = []
        for entry in entries:
            if entry.name.startswith(".") or entry.name in {"node_modules", "target", "build", "dist", "bin", "obj"}:
                continue
            try:
                observed = entry.lstat()
                if entry.is_symlink() or getattr(observed, "st_file_attributes", 0) & 0x400 or not entry.is_dir():
                    continue
            except OSError:
                continue
            candidates.append(entry)
        if git and ".git" in names and candidates:
            relative = [entry.name + "/" for entry in candidates]
            try:
                ignored = subprocess.run([git, "-C", os.fspath(folder), "check-ignore", "-z", "--stdin"],
                                         input="\0".join(relative).encode() + b"\0", capture_output=True, timeout=3,
                                         check=False, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
                if ignored.returncode not in {0, 1}:
                    continue
                rejected = {part.rstrip("/") for part in ignored.stdout.decode(errors="replace").split("\0")}
                candidates = [entry for entry in candidates if entry.name not in rejected]
            except (OSError, TimeoutError, subprocess.TimeoutExpired):
                continue
        queue.extend((entry, level + 1) for entry in reversed(candidates))
    return {"verified": True, "matches": matches, "inspected": inspected, "truncated": bool(queue)}
