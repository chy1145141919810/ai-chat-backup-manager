"""Codex sessions (`rollout-*.jsonl`, optionally zstd-compressed).

See `chatgpt_export` for the web app.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from app.adapters import chatgpt_export
from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalConversation,
    Role,
    ScanEvent,
    ScanWarning,
)
from app.adapters.conversations_json import parse_conversations, parse_records
from app.adapters.exports import ExportFile
from app.adapters.local_files import (
    MessageLog,
    ReadStats,
    as_dict,
    as_list,
    blocks_text,
    clean_text,
    make_title,
    missing_folders,
    optional_text,
    parse_time,
    query_readonly,
    read_jsonl,
    scan_conversation,
    to_json,
    walk_files,
)
from app.workspaces import comparable_path, innermost, is_scratch_folder, strip_extended_prefix

_FOLDERS = ("sessions", "archived_sessions")
_SUFFIXES = (".jsonl", ".jsonl.zst")
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=\.jsonl)", re.IGNORECASE)
_STATE = re.compile(r"state_(\d+)\.sqlite")
_THREAD_COLUMNS = (
    "id",
    "rollout_path",
    "created_at",
    "updated_at",
    "cwd",
    "name",
    "title",
    "model",
    "first_user_message",
    "archived",
    "git_branch",
    "attached_thread_parent_id",
)
# How Codex begins a side chat, in the name of the user.
_SIDE_CHAT = "Side conversation boundary."
_PARENT_CHAT = re.compile(r'Parent chat:\s*\{[^{}]*"threadId"\s*:\s*"([^"]+)"')
_ROLES: dict[str, Role] = {
    "user": "user",
    "assistant": "assistant",
    "system": "system",
    "developer": "system",
    "tool": "tool",
}
_CALLS = frozenset({"custom_tool_call", "function_call"})
_OUTPUTS = frozenset({"custom_tool_call_output", "function_call_output"})


def _file_id(file: Path | str) -> str:
    """The UUID in a rollout's name, or the bare name if it has none."""
    name = re.split(r"[\\/]", str(file))[-1]
    match = _UUID.search(name)
    return match[0].lower() if match else name.split(".jsonl")[0]


class ChatGPTAdapter(BaseProviderAdapter):
    provider_id = "chatgpt"

    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        if warning := missing_folders(paths, _FOLDERS):
            yield warning
            return
        threads: dict[str, dict[str, Any]] = {}
        projects: dict[str, str] = {}
        files: dict[str, Path] = {}
        for root in paths:
            for thread in _read_threads(root):
                threads.setdefault(str(thread["id"]), thread)
            projects = {**_read_projects(root), **projects}
            for folder in _FOLDERS:
                for found in walk_files(root / folder, _SUFFIXES):
                    if isinstance(found, ScanWarning):
                        yield found
                        continue
                    # Around compression or archiving, a rollout can exist twice.
                    known = files.get(_file_id(found))
                    if known is None or _preference(found) > _preference(known):
                        files[_file_id(found)] = found

        owners = {
            _file_id(thread["rollout_path"]): thread_id
            for thread_id, thread in threads.items()
            if thread.get("rollout_path")
        }
        # A long thread continues in further files whose names carry an id of their own.
        # They are grouped by thread id, which must come out the same in every scan.
        groups: dict[str, list[Path]] = {}
        for file_id, file in files.items():
            if file_id in threads:
                thread_id = file_id
            elif file_id in owners:
                thread_id = owners[file_id]
            else:
                try:
                    thread_id = _thread_id(file)
                except Exception as exc:
                    yield ScanWarning(message=f"Cannot read {file.name}: {type(exc).__name__}")
                    continue
            groups.setdefault(thread_id, []).append(file)

        for thread_id, members in groups.items():
            members.sort(key=lambda file: (_file_id(file) != thread_id, file.name))
            yield scan_conversation(
                thread_id,
                members,
                since,
                lambda i=thread_id, m=members: _parse(i, m, threads.get(i, {}), projects),
                known=_known(threads.get(thread_id, {}), projects),
            )

    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation | ScanWarning]:
        yield from parse_conversations(export, chatgpt_export.parse_conversation)
        with ExportFile(export) as opened:
            for name in opened.names():
                if name.split("/")[-1] == "group_chats.json":
                    chats = opened.records(name, key="chats")
                    for event in parse_records(chats, chatgpt_export.parse_group_chat):
                        if isinstance(event, ScanWarning) or event.messages:
                            yield event


def _preference(file: Path) -> tuple[float, bool]:
    try:
        return file.stat().st_mtime, file.suffix != ".zst"
    except OSError:
        return 0.0, False


def _state_file(root: Path) -> Path | None:
    versions = [
        (int(match[1]), path)
        for path in root.glob("state_*.sqlite")
        if (match := _STATE.fullmatch(path.name))
    ]
    return max(versions)[1] if versions else None


def _read_threads(root: Path) -> list[dict[str, Any]]:
    file = _state_file(root)
    rows = query_readonly(file, "threads", _THREAD_COLUMNS) if file else []
    return [row for row in rows if row.get("id")]


def _read_projects(root: Path) -> dict[str, str]:
    """The folders of the projects in Codex, each with the name of its project."""
    file = _state_file(root)
    if file is None:
        return {}
    names = {
        row.get("id"): name
        for row in query_readonly(file, "projects", ("id", "name"))
        if (name := make_title(row.get("name")))
    }
    return {
        comparable_path(path): names[row["project_id"]]
        for row in query_readonly(file, "project_roots", ("project_id", "path"))
        if row.get("project_id") in names and (path := optional_text(row.get("path")))
    }


def _known(thread: dict[str, Any], projects: dict[str, str]) -> dict[str, Any]:
    """What the database alone tells about a thread."""
    known: dict[str, Any] = {"title": _thread_title(thread)}
    if parent := optional_text(thread.get("attached_thread_parent_id")):
        known["metadata"] = {"side_parent_id": parent}
    cwd = optional_text(thread.get("cwd"))
    # Without any project, the tables may just be missing or unreadable.
    if cwd and projects:
        project = innermost(cwd, projects)
        known |= {"category": "project" if project else "code", "workspace": project}
    return known


def _thread_title(thread: dict[str, Any]) -> str | None:
    """`name` is what Codex shows; `title` often is just the beginning of the first prompt."""
    for column in ("name", "title", "first_user_message"):
        if title := make_title(thread.get(column)):
            return title
    return None


def _meta_id(payload: dict[str, Any]) -> str | None:
    return optional_text(payload.get("id")) or optional_text(payload.get("session_id"))


def _thread_id(file: Path) -> str:
    """Read just the first record, which names the thread."""
    first = next(read_jsonl(file), {})
    if first.get("type") == "session_meta" and (found := _meta_id(as_dict(first.get("payload")))):
        return found
    return _file_id(file)


def _parse(
    thread_id: str, files: list[Path], thread: dict[str, Any], projects: dict[str, str]
) -> CanonicalConversation:
    log = MessageLog()
    stats = ReadStats()
    meta: dict[str, Any] = {}
    workspace: str | None = None
    model: str | None = None
    first_user_text: str | None = None
    side_parent = optional_text(thread.get("attached_thread_parent_id"))
    first_time: datetime | None = None
    last_time: datetime | None = None

    for file in files:
        # Ordinals are only unique within a file.
        prefix = "" if file is files[0] else f"{_file_id(file)}:"
        tool_names: dict[str, Any] = {}
        for index, record in enumerate(read_jsonl(file, stats)):
            payload = as_dict(record.get("payload"))
            kind = record.get("type")
            at = parse_time(record.get("timestamp"))
            if at is not None:
                first_time = min(first_time or at, at)
                last_time = max(last_time or at, at)
            if kind == "session_meta":
                meta = meta or payload
                workspace = workspace or optional_text(payload.get("cwd"))
            elif kind == "turn_context":
                model = optional_text(payload.get("model")) or model
                workspace = workspace or optional_text(payload.get("cwd"))
            if kind != "response_item":
                continue

            ordinal = f"{prefix}ord-{record.get('ordinal', f'line{index}')}"
            item = payload.get("type")
            call_id = optional_text(payload.get("call_id"))
            if item == "message":
                role = _ROLES.get(str(payload.get("role")), "assistant")
                text = blocks_text(payload.get("content"))
                if side_parent is None and role == "user" and text.startswith(_SIDE_CHAT):
                    found = _PARENT_CHAT.search(text)
                    side_parent = found[1] if found else None
                if role == "user" and first_user_text is None and not _is_injected(text):
                    first_user_text = make_title(text)
                log.add(
                    optional_text(payload.get("id")) or ordinal,
                    role,
                    text,
                    model=model if role == "assistant" else None,
                    created_at=at,
                )
            elif item == "reasoning":
                # Only the summary is readable, the reasoning itself is encrypted.
                log.add(
                    optional_text(payload.get("id")) or ordinal,
                    "assistant",
                    blocks_text(payload.get("summary")),
                    kind="thinking",
                    model=model,
                    created_at=at,
                )
            elif item in _CALLS:
                if call_id:
                    tool_names[call_id] = payload.get("name")
                arguments = payload.get("input")
                log.add(
                    call_id or f"{ordinal}-call",
                    "assistant",
                    to_json(payload.get("arguments") if arguments is None else arguments) or "{}",
                    kind="tool_call",
                    tool_name=payload.get("name"),
                    model=model,
                    created_at=at,
                )
            elif item in _OUTPUTS:
                output = payload.get("output")
                log.add(
                    f"{call_id}:out" if call_id else f"{ordinal}-out",
                    "tool",
                    blocks_text(output) if _is_blocks(output) else to_json(output),
                    kind="tool_result",
                    tool_name=payload.get("name") or tool_names.get(call_id or ""),
                    created_at=at,
                )

    cwd = optional_text(thread.get("cwd"))
    workspace = workspace or (strip_extended_prefix(cwd) if cwd else None)
    project = innermost(cwd or workspace, projects) if cwd or workspace else None
    scratch = not project and is_scratch_folder(workspace)
    metadata = {
        "cwd": workspace if project else None,
        "scratch_cwd": workspace if scratch else None,
        "archived": bool(thread.get("archived")) or "archived_sessions" in files[-1].parts,
        "git_branch": optional_text(thread.get("git_branch"))
        or optional_text(as_dict(meta.get("git")).get("branch")),
        "parent_thread_id": optional_text(meta.get("parent_thread_id")),
        "side_parent_id": side_parent,
        "skipped_lines": stats.bad_lines,
    }
    return CanonicalConversation(
        external_id=thread_id,
        title=_thread_title(thread) or first_user_text,
        category="project" if project else "code",
        workspace=project or (None if scratch else workspace),
        model=model or optional_text(thread.get("model")),
        source_path=clean_text(str(files[-1])),
        created_at=parse_time(meta.get("timestamp"))
        or first_time
        or parse_time(thread.get("created_at")),
        updated_at=last_time or parse_time(thread.get("updated_at")),
        metadata={key: value for key, value in metadata.items() if value},
        messages=log.values(),
    )


def _is_blocks(output: Any) -> bool:
    return bool(as_list(output)) and all(isinstance(b, dict) and "type" in b for b in output)


def _is_injected(text: str) -> bool:
    """Context that Codex sends in the user's name, which makes a poor title."""
    return not text.strip() or text.lstrip().startswith(("<", "# AGENTS.md", _SIDE_CHAT))
