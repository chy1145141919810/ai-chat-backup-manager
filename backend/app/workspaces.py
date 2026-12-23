"""Rules about the folders that conversations took place in."""

from __future__ import annotations

import re

_SCRATCH_LEAF = re.compile(
    r"(?:^|/)(?:scratch-\d{4}-\d{2}-\d{2}-[0-9a-f]+|(?i:codex)/\d{4}-\d{2}-\d{2}/[^/]+)/?$"
)


def is_scratch_folder(path: str | None) -> bool:
    """Whether Claude Desktop or Codex made up this folder for a session without a folder."""
    text = (path or "").replace("\\", "/")
    return "scratch-workspaces" in text or _SCRATCH_LEAF.search(text) is not None


def strip_extended_prefix(path: str) -> str:
    r"""Windows also writes `C:\x` as `\\?\C:\x`, and `\\server\x` as `\\?\UNC\server\x`."""
    match = re.match(r"[\\/]{2}\?[\\/](UNC[\\/])?", path, re.IGNORECASE)
    if match is None:
        return path
    return (path[:2] if match[1] else "") + path[match.end() :]


def comparable_path(path: str) -> str:
    """One spelling for each folder: forward slashes, and lower case on Windows."""
    text = strip_extended_prefix(path.strip()).replace("\\", "/")
    text = text.rstrip("/") or text[:1]
    return text.lower() if re.match(r"[A-Za-z]:|//", text) else text


def innermost(path: str, folders: dict[str, str]) -> str | None:
    """The value of the deepest folder that contains ``path``; keys are comparable paths."""
    current = comparable_path(path)
    while current:
        if current in folders:
            return folders[current]
        parent = current.rpartition("/")[0]
        current = parent or ("/" if current.startswith("/") and current != "/" else "")
    return None
