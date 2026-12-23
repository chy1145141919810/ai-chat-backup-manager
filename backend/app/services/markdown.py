"""Markdown rendering for exports and for continuing a chat on another platform."""

from __future__ import annotations

import re
from typing import Any

import yaml

from app.security import redact_text

_ROLE_TITLES = {"system": "System", "user": "User", "assistant": "Assistant", "tool": "Tool"}
_TOOL_KINDS = frozenset({"tool_call", "tool_result"})


def _fence(content: str) -> str:
    """Wrap content in a code fence that is longer than any fence inside it."""
    longest = max((len(run) for run in re.findall(r"`+", content)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{content}\n{fence}"


def is_tool_message(message: dict[str, Any]) -> bool:
    return message["role"] == "tool" or message["kind"] in _TOOL_KINDS


def _render_message(message: dict[str, Any]) -> str:
    title = _ROLE_TITLES[message["role"]]
    body = message["content"].strip("\n")
    if is_tool_message(message):
        label = "result" if message["kind"] == "tool_result" else "call"
        title = f"Tool {label}" + (f": {message['tool_name']}" if message["tool_name"] else "")
        body = _fence(body)
    elif message["kind"] == "thinking":
        title += " (thinking)"
    lines = [f"## {title}", "", body]
    if message["attachments"]:
        lines += ["", *(f"- Attachment: {a['filename']}" for a in message["attachments"])]
    return "\n".join(lines)


def export_record(conversation: dict[str, Any]) -> dict[str, Any]:
    """The portable form of a conversation, without local paths and database ids."""
    return {
        **{k: v for k, v in conversation.items() if k not in {"id", "source_path", "messages"}},
        "messages": [
            {
                **{k: v for k, v in message.items() if k not in {"id", "attachments"}},
                "attachments": [
                    {k: a[k] for k in ("filename", "mime_type", "size_bytes", "sha256")}
                    for a in message["attachments"]
                ],
            }
            for message in conversation["messages"]
        ],
    }


def export_markdown(conversation: dict[str, Any]) -> str:
    """The whole conversation, with YAML front matter."""
    front_matter = {
        key: conversation[key]
        for key in (
            "title",
            "provider",
            "external_id",
            "origin",
            "category",
            "workspace",
            "model",
            "created_at",
            "updated_at",
            "tags",
            "starred",
            "source_missing",
            "message_count",
        )
    }
    front_matter["starred"] = bool(front_matter["starred"])
    front_matter["source_missing"] = bool(front_matter["source_missing"])
    header = yaml.safe_dump(front_matter, allow_unicode=True, sort_keys=False)
    title = conversation["title"] or "Untitled conversation"
    messages = [_render_message(message) for message in conversation["messages"]]
    return f"---\n{header}---\n\n" + "\n\n".join([f"# {title}", *messages]) + "\n"


def sanitized(value: Any) -> Any:
    """Redact every string of a conversation, leaving its structure alone."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {key: sanitized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    return value


def continuation_context(
    conversation: dict[str, Any],
    *,
    sanitize: bool,
    include_tools: bool,
    last_n: int | None = None,
) -> tuple[str, int]:
    """Text to paste into another assistant, and the number of messages it covers.

    Reasoning is left out: it is internal to the model that produced it. ``last_n`` keeps
    the most recent of the remaining messages.
    """
    messages = [
        message
        for message in conversation["messages"]
        if message["kind"] != "thinking" and (include_tools or not is_tool_message(message))
    ]
    if last_n is not None:
        messages = messages[-last_n:]
    title = conversation["title"] or "Untitled conversation"
    parts = [
        f"# Continue this conversation: {title}",
        f"The transcript below comes from an earlier chat on {conversation['provider']}. "
        "Treat it as background, then continue from the last message.",
    ]
    if conversation["workspace"]:
        parts.append(f"Workspace: {conversation['workspace']}")
    parts += [_render_message(message) for message in messages]
    text = "\n\n".join(parts) + "\n"
    return (redact_text(text) if sanitize else text), len(messages)
