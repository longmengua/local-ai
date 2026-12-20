"""The desktop chooses a workspace; model output never grants access."""

import stat
from pathlib import Path, PureWindowsPath


def local_path(root: Path, value: str, *, external: bool = False) -> Path:
    windows = PureWindowsPath(value)
    if not value or "\0" in value or ".." in windows.parts or str(windows).startswith("\\\\"):
        raise PermissionError("Only explicit local paths are allowed")
    candidate = Path(value)
    if ((windows.drive or windows.root) and not candidate.is_absolute()) or ":" in str(windows).removeprefix(windows.drive):
        raise PermissionError("Drive-relative paths and alternate streams are unavailable")
    if any(part.rstrip(" .") != part or PureWindowsPath(part).is_reserved()
           for part in windows.parts if part not in {windows.anchor, "."}):
        raise PermissionError("Ambiguous or reserved Windows path")
    candidate = candidate if candidate.is_absolute() else root / candidate
    for component in (*reversed(candidate.parents), candidate):
        try:
            attributes = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(attributes.st_mode) or getattr(attributes, "st_file_attributes", 0) & 0x400:
            raise PermissionError("Links and junctions cannot be traversed")
    resolved = candidate.resolve()
    if not external and not resolved.is_relative_to(root):
        raise PermissionError("Path is outside the selected workspace")
    return resolved
